"""
Auto-iterate: the per-turn counters and brakes behind AGENTS.md › Iteration Brakes
(spec agent-auto-iterate-2026-11-16 + its 2026-11-18 rulings; audit M1–M2, S1–S6, S11, S12).

The agent does not call anything to start counting: lib/runner.py, lib/walk_forward.py and
lib/param_scan.write_scan call in here. Inside an agent turn (BLAVE_TURN_ID, set by
runtime/agent_turn.py) every successful backtest whose code differs from the strategy's
current version is a counted run; the first one in a turn opens a session (round 0, the
baseline), the rest are rounds. The tier and limits come from the turn ledger the runtime
writes at turn start (state/iterate/<turn>.json):

  basic  only the pre-card free credit (account free_only), or status unreadable: 1 round
         (the adopted robust parameters), 3 when the user asked to optimise this turn
  full   card bound, a plan, own engine, cloud: up to 10 rounds, new rounds refused after
         30 minutes into the turn

Pinned (spec canary-1196-agent-issues-2026-12-18 §1-A): `pin(name)` before the first backtest marks the session's
round 0 as the user's own rules; however the session ends (finish, a stopped turn, a fault) current goes back to
round 0 and changed rounds stay in the version list only. A pin that could not be kept is recorded as `pin_missed`
(last, and a version event of kind iterate_pin_missed that runtime 1.1.198 tells the next turn; older runtimes skip it).

Type C (spec typec-iterate-return-floor-2026-11-27): good enough needs the return AND the Sharpe above the
benchmark, and a round is kept only when its return is not below the best round's or still beats the benchmark
(the return floor); finish puts a file whose round failed the floor back to the best round on either tier.

Strength differs by engine (audit M1): on Claude turns the ledger and iterate.json are
protected by the runtime's Edit deny rules and Bash guard; Codex runs workspace-write and
a BYO agent has no turn at all, so there this prevents misuse, not a determined bypass.

Outside an agent turn (manual runs, the daemon's restore / 更新績效 reruns, BYO over SSH)
nothing is counted or refused; scans still add to params_evaluated.
"""
import ast
import json
import logging
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import lib.strategy as S
from lib.winreplace import atomic_replace, load_json, read_retry

MAX_ROUNDS = {"basic": 1, "full": 10}
BASIC_ASKED_ROUNDS = 3          # 用戶自己說「幫我優化」:照現行 3 次 (Wei 11-18)
FULL_SESSION_S = 30 * 60        # turn-relative; the runtime's 35-min wall clock leaves the close its 5 minutes
MIN_TRADES = 30                 # fewer trades never becomes the best round
GOOD_P = 0.05
MIXED_GOOD_PCT = 80             # mixed Type C: beat ≥ 80% of random portfolios on Sharpe and on return
BOOT_N = 500
BOOT_SEED = 7
STALE_S = 40 * 60               # an open session from another turn older than this is dead whatever its pid says
QUIET_RERUN_TIMEOUT_S = 15 * 60
STOPS = ("good", "cap", "time", "steps", "credit", "user", "fault", "done")
_TURN_RE = re.compile(r"[0-9a-f]{16}")
_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")   # = runtime agent_turn._VERSION_EVENT_NAME_RE
VERSION_EVENTS_KEEP = 50                          # = runtime command_listener.VERSION_EVENTS_KEEP
# Sizing and the MCPT switch are fixed inside a session (ruling on audit S1): beating the benchmark by
# raising exposure moves return, not the edge, and MCPT = False removes the p-value the stop rule needs.
_LOCKED_RE = re.compile(r"^(MCPT|MCPT_N|SIZE|LEVERAGE\w*|\w+_LEVERAGE|POSITION_SIZE\w*|\w+_SIZE|VOL_TARGET|"
                        r"TARGET_VOL|VOL_CAP|MAX_WEIGHT\w*|GROSS\w*)$")

# finish(skip_scan=…): the reasons a flow may end without a parameter scan (AGENTS.md › Iteration Brakes)
SCAN_SKIP = {
    "slow": "the scan would take over ~5 minutes",
    "nothing_tunable": "no constant worth scanning",
    "failed": "the scan was run and could not finish, or there is too little data",
    "only_backtest": "the user asked only for a backtest, only for values they gave, or on a basic turn to tune one thing",
}
_SKIP_CALL = "finish(name, skip_scan=" + " | ".join(f"'{k}'" for k in SCAN_SKIP) + ")"
_TURN_END = "turn_end"   # close_turn: the turn is over, nobody is left to run a scan
# Module-level constants a values-only change may touch: the words that go with the numbers
_WORD_FIELDS = ("DISPLAY_NAME", "DESCRIPTION", "LOGIC", "VERSION_NOTE", "PLOT_SERIES")
_DATE_FIELDS = ("START", "END")   # the backtest dates count as values (references/lib.md › Adopt)

_prev_hash = {}   # strategy → code hash of its current version when this process's backtest started
_prev_code = {}   # strategy → that version's code (None: no version yet, or its file is unreadable)


class IterateRefused(SystemExit):
    """A refused run: exits like the runner's other refusals (message on stderr, status 1)."""


def _root():
    return Path(S._REPO_ROOT)


def _ledger_path(tid):
    return _root() / "state" / "iterate" / f"{tid}.json"


def _state_path(name):
    return _root() / "strategies" / str(name) / "iterate.json"


def _read(path):
    try:   # the runtime, the backtest and the agent's scripts read these while another process replaces them
        v = load_json(path, encoding="utf-8")
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    atomic_replace(tmp, path)


def turn():
    """This process's agent turn: the ledger dict, or None outside a turn. A turn id with no
    readable ledger (forged, or an older runtime) is a basic turn — fail closed (ruling S6)."""
    tid = os.environ.get("BLAVE_TURN_ID") or ""
    if not tid:
        return None
    led = _read(_ledger_path(tid)) if _TURN_RE.fullmatch(tid) else None
    if not led or led.get("tier") not in MAX_ROUNDS:
        return {"turn": tid, "tier": "basic", "max_rounds": MAX_ROUNDS["basic"], "deadline": None, "unread": True}
    return led


def _load(name):
    st = _read(_state_path(name)) or {}
    for k in ("rounds_total", "params_evaluated", "sessions"):
        st[k] = st[k] if isinstance(st.get(k), int) and st[k] >= 0 else 0
    if not isinstance(st.get("open"), dict):
        st["open"] = None
    return st


def _current_version(name):
    idx = S.load_index(name) or {}
    cur = idx.get("current")
    for item in idx.get("items") or []:
        if isinstance(item, dict) and item.get("n") == cur:
            return cur, item.get("code_hash")
    return None, None


def _locked(src):
    """Module-level sizing / MCPT constants as source text (compared, never evaluated)."""
    out = {}
    try:
        tree = ast.parse(src.decode("utf-8", "replace") if isinstance(src, bytes) else src)
    except SyntaxError:
        return out
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and _LOCKED_RE.match(t.id):
                    out[t.id] = ast.dump(node.value)
    return out


def _numbers(node):
    """A literal number, arithmetic on literal numbers (0.05 / 100), or a tuple / list of them. A bool is a switch,
    not a value."""
    if isinstance(node, (ast.Tuple, ast.List)):
        return bool(node.elts) and all(_numbers(e) for e in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
        return _numbers(node.left) and _numbers(node.right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _numbers(node.operand)
    return isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)


def _is_value(node):
    """A module-level assignment a values-only change may touch: numbers, the backtest dates, or their wording."""
    if not isinstance(node, ast.Assign):
        return False
    names = [t.id if isinstance(t, ast.Name) else None for t in node.targets]
    date = isinstance(node.value, ast.Constant) and (node.value.value is None or isinstance(node.value.value, str))
    return (_numbers(node.value) or all(n in _WORD_FIELDS for n in names)
            or (date and all(n in _DATE_FIELDS for n in names)))


def _logic(code):
    """The code without its comments, its values (_is_value) and bare strings."""
    tree = ast.parse(code)
    tree.body = [n for n in tree.body
                 if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) and not _is_value(n)]
    return ast.dump(tree)


def _values_only(old, src):
    """Is `src` the stored code `old` with other parameter values? False when it cannot be told."""
    if not isinstance(old, str):
        return False
    try:
        return _logic(old.lstrip("\ufeff")) == _logic(src.decode("utf-8-sig"))
    except (SyntaxError, ValueError, RecursionError):
        return False


def _alive(op):
    if time.time() - (op.get("started") or 0) > STALE_S:
        return False
    pid_s, _, stamp = str(op.get("pid") or "").partition(":")
    if not pid_s.isdigit():
        return True
    from lib.guard import _proc_started
    now = _proc_started(int(pid_s))
    return now is None or not stamp or now == stamp


def _close_as_is(name, st, stop="fault", pin_missed=False):
    """Closed as it stands, no revert and no rerun: a session whose turn ended without the runtime's close (killed
    by the bridge; this runs inside a backtest that holds the strategy's lock), or a turn the user stopped."""
    op = st["open"]
    st["last"] = _summary(op, stop, st, pin_missed)
    st["open"] = None
    _write(_state_path(name), st)


def _close_other(name, st):
    """Another turn's session is open: refused while that turn lives, else closed as it stands. The file may hold this
    turn's code already: never restored here, only recorded when current moved off a pinned round 0."""
    op = st["open"]
    if _alive(op):
        _refuse(f"Another conversation is iterating {name} right now. Nothing was run. Wait for it to "
                "finish, then run this again.")
    missed = bool(op.get("pinned")) and _current_version(name)[0] != _round0(op)
    _close_as_is(name, st, pin_missed=missed)
    if missed:
        _record_pin_missed(name, op)


def _round0(op):
    rounds = (op or {}).get("rounds") or []
    return rounds[0].get("n") if rounds and isinstance(rounds[0], dict) else None


def _summary(op, stop, st, pin_missed=False):
    pinned = bool(op.get("pinned"))
    best = op.get("best")
    return {"turn": op.get("turn"), "tier": op.get("tier"), "rounds": max(len(op.get("rounds") or []) - 1, 0),
            "best": best, "stop": stop if stop in STOPS else "done",
            "params_evaluated": st.get("params_evaluated", 0), "closed": int(time.time()), "pinned": pinned,
            "best_changed": best if pinned and best is not None and best != _round0(op) else None,
            "pin_missed": bool(pinned and pin_missed), "scanned": int(_scanned(st, op)),
            # open.rounds trimmed to the verdict fields: the runtime sends a closed session's unsent iter_round from it
            "round_log": [{k: r[k] for k in ("n", "kept", "eligible", "floor") if k in r}
                          for r in op.get("rounds") or [] if isinstance(r, dict)]}


def _refuse(msg):
    raise IterateRefused("❌ " + msg)


def before_backtest(name, src):
    """lib/runner calls this with the backtest lock held, before any data is fetched. Same code as the
    current version → always allowed and never counted (a rerun after an error, the exec-test rerun)."""
    t = turn()
    if t is None or src is None:
        return
    try:
        cur, cur_hash = _current_version(name)
        _prev_hash[name] = cur_hash
        if cur_hash and S.hash_matches(src, cur_hash):
            return
        _prev_code[name] = (_read(S.versions_dir(name) / f"v{cur}.json") or {}).get("code") if cur is not None else None
        st = _load(name)
        op = st["open"]
        if op and op.get("turn") != t["turn"]:
            _close_other(name, st)
            op = None
        if op is None:
            last = st.get("last") or {}
            if last.get("turn") == t["turn"]:   # audit 0.1.59 B-2: a second session would start the round count over
                _refuse(f"{name} was already finished this turn ({last.get('rounds', 0)} round(s), stop={last.get('stop')}). "
                        "Nothing was run. Report the finished version; changing it again is for the next turn.")
            return
        used = len(op.get("rounds") or []) - 1
        if used >= op.get("max_rounds", MAX_ROUNDS["basic"]):
            _refuse(f"Round limit reached for {name} this turn ({used}/{op.get('max_rounds')}, {op.get('tier')} "
                    "tier). Nothing was run. Call lib.iterate.finish('" + str(name) + "') and report.")
        if op.get("deadline") and time.time() > op["deadline"]:
            _refuse(f"This turn's iteration time is used up. Nothing was run. Call "
                    f"lib.iterate.finish('{name}') and report how many rounds were done.")
        moved = sorted(k for k in set(op.get("locked") or {}) | set(_locked(src))
                       if (op.get("locked") or {}).get(k) != _locked(src).get(k))
        if moved:
            _refuse(f"{', '.join(moved)} changed during iteration of {name}. Position size, leverage and the MCPT "
                    "settings stay as they were at the start of this session. Put them back; nothing was run.")
    except IterateRefused:
        raise
    except Exception as e:   # bookkeeping must never be the reason a backtest fails
        logging.warning("iterate: before_backtest skipped: %s", e)


def _sharpe(r):
    n = len(r)
    if n < 2:
        return 0.0
    m = sum(r) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1))
    return m / sd * math.sqrt(365) if sd > 0 else 0.0


def _daily(name, n):
    blob = _read(S.versions_dir(name) / f"v{n}.json") or {}
    return dict(zip(blob.get("daily_dates") or [], blob.get("daily_returns") or []))


def improved(name, new_n, best_n):
    """Ruling on audit S2: paired bootstrap over the two versions' common days; the Sharpe difference
    has to exceed one bootstrap standard error. Returns (bool, diff, se)."""
    import numpy as np
    a, b = _daily(name, new_n), _daily(name, best_n)
    days = sorted(set(a) & set(b))
    if len(days) < 30:
        return False, None, None
    x = np.array([a[d] for d in days], dtype=float)
    y = np.array([b[d] for d in days], dtype=float)
    diff = _sharpe(x.tolist()) - _sharpe(y.tolist())
    rng = np.random.default_rng(BOOT_SEED)
    idx = rng.integers(0, len(days), size=(BOOT_N, len(days)))

    def sh(m):
        sd = m.std(axis=1, ddof=1)
        return np.where(sd > 0, m.mean(axis=1) / np.where(sd > 0, sd, 1) * math.sqrt(365), 0.0)

    se = float(np.std(sh(x[idx]) - sh(y[idx]), ddof=1))
    return bool(diff > 0 and diff > se), round(diff, 4), round(se, 4)


def _is_type_c(stats):
    return "benchmark_bh" in stats or "benchmark_strategy_sharpe_pct" in stats


def beats_benchmark_return(stats):
    """Type C: True / False whether the return beats the benchmark's (mixed: ≥ MIXED_GOOD_PCT of random
    portfolios on return); None when a number is missing or not finite — unknown, not a loss."""
    if "benchmark_strategy_sharpe_pct" in stats:
        pct = stats.get("benchmark_strategy_ret_pct")
        return pct >= MIXED_GOOD_PCT if _finite(pct) else None
    bh, ret = stats.get("benchmark_bh"), stats.get("Total Return [%]")
    b = bh.get("ret_pct") if isinstance(bh, dict) else None
    return ret > b if _finite(ret) and _finite(b) else None


def good_enough(stats):
    """Ruling on audit S1, internal stop rule only (never a verdict to the user). Type A: Sharpe beats the
    same symbol's buy-and-hold Sharpe and MCPT p < 0.05 (no p-value = not good). Type C: Sharpe and return
    both beat the buy-and-hold benchmark's; mixed Type C: ≥ 80% of random portfolios on both. A benchmark
    return that cannot be compared is not good, like a missing p-value."""
    sharpe = stats.get("Sharpe Ratio")
    if not isinstance(sharpe, (int, float)):
        return False
    if "benchmark_strategy_sharpe_pct" in stats:
        pct = stats.get("benchmark_strategy_sharpe_pct")
        return isinstance(pct, (int, float)) and pct >= MIXED_GOOD_PCT and beats_benchmark_return(stats) is True
    bh = stats.get("benchmark_bh")
    if isinstance(bh, dict):
        b = bh.get("sharpe_ratio")
        return isinstance(b, (int, float)) and sharpe > b and beats_benchmark_return(stats) is True
    b, p = stats.get("Benchmark Sharpe Ratio"), stats.get("MCPT p-value")
    return isinstance(b, (int, float)) and isinstance(p, (int, float)) and sharpe > b and p < GOOD_P


def _exposure(weights):
    """Peak gross exposure of the run's weights (1-D: one symbol; 2-D: summed across symbols per bar).
    None when there is nothing finite to measure — then exposure is not compared."""
    if weights is None:
        return None
    import numpy as np
    a = np.abs(np.asarray(weights, dtype=float))
    if a.ndim > 1:
        a = np.nansum(a, axis=-1)
    a = a[np.isfinite(a)]
    return float(a.max()) if a.size else None


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _new_session(t, src, exposure, pinned):
    return {"turn": t["turn"], "tier": t["tier"], "max_rounds": t.get("max_rounds", MAX_ROUNDS["basic"]),
            "deadline": t.get("deadline"), "started": time.time(), "pid": os.environ.get("BLAVE_TURN_PID"),
            "locked": _locked(src), "exposure0": exposure, "best": None, "rounds": [],
            "pinned": pinned, "values_only": True}


def _judge(name, op, rnd, stats):
    """Is `rnd` better than the session's best round so far: fills kept (diff, se, floor) and moves op["best"]."""
    if not rnd["eligible"] or rnd["n"] is None:
        return
    if op.get("best") is None:
        rnd["kept"] = True
    else:
        rnd["kept"], rnd["diff"], rnd["se"] = improved(name, rnd["n"], op["best"])
        if _is_type_c(stats):   # the return floor: not below the best round's, or still above the benchmark
            best_r = next((r for r in reversed(op["rounds"]) if r["n"] == op["best"]), None)
            b_ret = best_r.get("ret") if best_r else None
            rnd["floor"] = (not _finite(rnd["ret"]) or not _finite(b_ret) or rnd["ret"] >= b_ret
                            or beats_benchmark_return(stats) is True)
            rnd["kept"] = rnd["kept"] and rnd["floor"]
    if rnd["kept"]:
        op["best"] = rnd["n"]


def after_backtest(name, src, stats, version, weights=None):
    """lib/runner calls this after stats.json is written and the version minted, still under the lock.
    `weights` is the run's position / weight array; its exposure is measured here so a bad array cannot fail
    the backtest (audit 0.1.59 B-7)."""
    t = turn()
    if t is None or src is None:
        return
    try:
        exposure = _exposure(weights)
        prev, prev_code = _prev_hash.pop(name, None), _prev_code.pop(name, None)
        if prev and S.hash_matches(src, prev):
            return
        st = _load(name)
        op = st["open"]
        if op is None or op.get("turn") != t["turn"]:
            op = _new_session(t, src, exposure, name in (t.get("pinned") or []))
            st["sessions"] += 1
        op["values_only"] = bool(op.get("values_only")) and _values_only(prev_code, src)
        trades = stats.get("Trades") if isinstance(stats.get("Trades"), int) else 0
        e0 = op.get("exposure0")
        eligible = trades >= MIN_TRADES and (not _finite(exposure) or not _finite(e0) or exposure <= e0 * (1 + 1e-6) + 1e-12)
        ret = stats.get("Total Return [%]")
        rnd = {"n": version, "trades": trades, "sharpe": stats.get("Sharpe Ratio"), "ret": ret if _finite(ret) else None,
               "good": good_enough(stats), "eligible": eligible, "kept": False, "gap": _gap(stats)}
        _judge(name, op, rnd, stats)
        st["exposure"] = [version, exposure]
        op["rounds"].append(rnd)
        k = len(op["rounds"]) - 1
        if k:
            st["rounds_total"] += 1
        st["params_evaluated"] += 1
        st["open"] = op
        _write(_state_path(name), st)
        _ledger_add(t, name)
        best = next((r for r in op["rounds"] if r["n"] == op.get("best")), None)
        print(f"  Iteration: round {k}/{op['max_rounds']} ({op['tier']}) — "
              + ("baseline" if not k else "kept as best" if rnd["kept"] else
                 "not kept: return fell below the best round's and trails the benchmark" if rnd.get("floor") is False else
                 "not better than the best round beyond noise" if eligible else
                 f"not eligible ({'fewer than ' + str(MIN_TRADES) + ' position changes' if trades < MIN_TRADES else 'exposure went up'})")
              + f"; best so far v{op.get('best')}, good enough: {'yes' if best and best['good'] else 'no'}; "
              f"parameter sets evaluated on this strategy: {st['params_evaluated']}"
              + ("" if best and best["good"] else f"; {(best or {}).get('gap') or rnd['gap']}")
              + f"; {_left(op, k)}"
              + (f"; pinned: the user's v{_round0(op)} stays current" if op.get("pinned") and k else "")
              + (f"; only if this run fixed a bug in the one before: python3 -m lib.iterate fault {name}, or the wrong one is put back"
                 if k == 1 and not op.get("based") and not _scanned(st, op) else "")
              + (SCAN_HINT if k and _scan_due(st, op, k, best) else "" if k else
                 "; if the flow runs, the parameter scan is next" + (", good enough or not" if best and best["good"] else "")
                 + ("" if op["values_only"] or _scanned(st, op) else f" (cannot be scanned: {_SKIP_CALL})"))
              + (f"; built from the user's drawing, tuned only when they ask: read {DRAWN_GUIDE} first" if _drawn(src) else ""))
    except Exception as e:
        logging.warning("iterate: after_backtest skipped: %s", e)


SCAN_HINT = ("; no parameter scan yet this turn: run it before finish, unless AGENTS.md lets you skip it (over ~5 minutes, "
             "only a backtest was asked, only new parameter values were given) or nothing is tunable: " + _SKIP_CALL)


def _scan_due(st, op, k, best):
    """The later rounds' scan reminder: full tier, best round not good enough yet, a round and time left."""
    return (op.get("tier") == "full" and not (best and best["good"]) and k < op.get("max_rounds", 0)
            and not (op.get("deadline") and time.time() > op["deadline"]) and not _scanned(st, op))


def _gap(stats):
    """good_enough's rule with this run's numbers, for the Iteration line (spec canary-1196 §2-C)."""
    def f(x, d=2):
        return f"{x:.{d}f}" if _finite(x) else "n/a"
    sh = stats.get("Sharpe Ratio")
    if "benchmark_strategy_sharpe_pct" in stats:
        return (f"good enough needs ≥ {MIXED_GOOD_PCT}% of random portfolios on Sharpe and on return (now "
                f"{f(stats.get('benchmark_strategy_sharpe_pct'), 0)}%, {f(stats.get('benchmark_strategy_ret_pct'), 0)}%)")
    bh = stats.get("benchmark_bh")
    if "benchmark_bh" in stats and not isinstance(bh, dict):
        return "good enough needs the buy-and-hold benchmark and it is unavailable this run, so it cannot be reached"
    if isinstance(bh, dict):
        return (f"good enough needs Sharpe and return above the benchmark's (now Sharpe {f(sh)} vs "
                f"{f(bh.get('sharpe_ratio'))}, return {f(stats.get('Total Return [%]'), 1)}% vs {f(bh.get('ret_pct'), 1)}%)")
    p = stats.get("MCPT p-value")
    if not _finite(p):
        return "good enough needs an MCPT p-value and MCPT is off, so this session cannot reach it"
    return (f"good enough needs MCPT p < {GOOD_P} and Sharpe above buy-and-hold "
            f"(now p={f(p)}, Sharpe {f(sh)} vs {f(stats.get('Benchmark Sharpe Ratio'))})")


def _left(op, k):
    left = f"{max(op.get('max_rounds', MAX_ROUNDS['basic']) - k, 0)} round(s)"
    if op.get("deadline"):
        left += f" or {max(math.ceil((op['deadline'] - time.time()) / 60), 0)} min"
    return left + " left"


LEDGER_LOCK_WAIT_S = 5


class _ledger_lock:
    """The turn ledger's read-modify-write (`strategies`, `flags`) under a lock file: two backtests of one turn
    must not overwrite each other's entry. Not obtained in LEDGER_LOCK_WAIT_S → the write goes ahead unlocked."""

    def __init__(self, path):
        self.lock = Path(path).with_name(Path(path).name + ".lock")
        self.fd = None

    def __enter__(self):
        fcntl, msvcrt = getattr(S, "fcntl", None), getattr(S, "msvcrt", None)
        try:
            self.fd = os.open(self.lock, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            return self
        deadline = time.monotonic() + LEDGER_LOCK_WAIT_S
        while True:
            try:
                if fcntl is not None:
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif msvcrt is not None:
                    msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    logging.warning("iterate: ledger lock not obtained, writing unlocked")
                    return self
                time.sleep(0.05)

    def __exit__(self, *exc):
        if self.fd is None:
            return False
        msvcrt = getattr(S, "msvcrt", None)
        if getattr(S, "fcntl", None) is None and msvcrt is not None:
            try:   # Windows: unlock the byte before closing (closing alone may leave it held a while)
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(self.fd)
        return False


def _ledger_add(t, name):
    if t.get("unread"):
        return
    path = _ledger_path(t["turn"])
    with _ledger_lock(path):
        led = _read(path)
        if led is None:
            return
        names = led.get("strategies") if isinstance(led.get("strategies"), list) else []
        if name not in names:
            led["strategies"] = names + [name]
            _write(path, led)


BT_FLAGS = ("no_source", "nomatch")
BT_FLAGS_MAX = 20


def flag_backtest(why):
    """lib/runner: one backtest's bt_flagged value into this turn's ledger (`flags`); runtime
    iterate_turn_end sends one chunk per entry. Outside a turn or on an unread ledger: nothing."""
    t = turn()
    if why not in BT_FLAGS or not t or t.get("unread"):
        return
    path = _ledger_path(t["turn"])
    with _ledger_lock(path):
        led = _read(path)
        if led is None:
            return
        flags = led.get("flags") if isinstance(led.get("flags"), list) else []
        if len(flags) < BT_FLAGS_MAX:
            led["flags"] = flags + [why]
            _write(path, led)


# one value per turn and event: the later in the list stays; a turn that read some source and failed on some is "partial"
MC_EVENTS = {"mc_import": ("read", "partial", "unread"), "mc_data": ("ok", "none", "refused")}


def note_mc(event, value):
    """lib/mc_import, lib/mc_data: how reading the user's MultiCharts went, into this turn's ledger (`mc`); runtime
    iterate_turn_end sends one chunk per event. No names, no paths. Never raises: it must not cost the user the answer."""
    try:
        t, known = turn(), MC_EVENTS.get(event, ())
        if value not in known or not t or t.get("unread"):
            return
        path = _ledger_path(t["turn"])
        with _ledger_lock(path):
            led = _read(path)
            if led is None:
                return
            mc = led.get("mc") if isinstance(led.get("mc"), dict) else {}
            was = mc.get(event) if mc.get(event) in known else value
            new = value if was == value else "partial" if event == "mc_import" else max(was, value, key=known.index)
            led["mc"] = {**mc, event: new}
            _write(path, led)
    except Exception as e:
        logging.getLogger(__name__).debug("note_mc: %s", type(e).__name__)


def _scanned(st, op):
    """A parameter scan ran this turn. scan_turn: a scan before the first changed-code backtest comes
    before the session opens, so op["scanned"] misses it."""
    return bool(op.get("scanned") or st.get("scan_turn") == op.get("turn"))


def _scan_owed(name, st, op):
    """finish() is called with the flow's parameter scan still to do. Not on a session that only tried other values
    (Adopt: one backtest, then stop), one without a round left to adopt a result or past its time, a backtest that
    never traded, or a strategy the flow may only check (plan: live, library as installed)."""
    rounds = op.get("rounds") or []
    return not (_scanned(st, op) or op.get("values_only", True)
                or len(rounds) - 1 >= op.get("max_rounds", MAX_ROUNDS["basic"])
                or (op.get("deadline") and time.time() > op["deadline"])
                or not any(r.get("trades") for r in rounds)
                or plan(name)["checks_only"])


def _running(op):
    """The flow is running on this session: a round past the baseline, or a parameter scan. A baseline alone is
    what every changed-code backtest opens (an Adopt prompt, a library install as is, "just backtest it"):
    no flow, so the turn's close drops it without a rerun or a telemetry line (audit 0.1.59 B-4). A session opened by
    base() always runs: an edit nobody backtested must not outlive it either."""
    return len(op.get("rounds") or []) > 1 or bool(op.get("scanned") or op.get("based"))


def _keep(op):
    """The version a session that ends early must leave: round 0 when pinned, the best so far when it started from a
    version the user already had (base). None: closed as it stands."""
    return _round0(op) if op.get("pinned") else op.get("best") if op.get("based") else None


def before_walk_forward(name):
    """Out-of-sample validation does not pick rounds (spec §5): refused while this turn's full-tier flow is
    running. finish() closes it; the walk-forward then runs once on the final version."""
    t = turn()
    if t is None:
        return
    op = _load(name)["open"]
    if op and op.get("turn") == t["turn"] and op.get("tier") == "full" and _running(op):
        _refuse(f"{name} is still being iterated. Out-of-sample validation runs once, after "
                f"lib.iterate.finish('{name}'). Nothing was run.")


def note_params(name, n):
    """lib/param_scan.write_scan: every scanned cell counts toward params_evaluated (ruling on audit S3)."""
    try:
        if not name or not isinstance(n, int) or n <= 0 or not (_root() / "strategies" / str(name)).is_dir():
            return
        st = _load(name)
        st["params_evaluated"] += n
        t, op = turn(), st["open"]
        if t:
            st["scan_turn"] = t["turn"]
        if t and op and op.get("turn") == t["turn"]:
            op["scanned"] = True
        _write(_state_path(name), st)
    except Exception as e:
        logging.warning("iterate: params count skipped: %s", e)


def _python():
    return sys.executable


def _quiet_rerun(name, chart=False):
    """The background-style rerun a restore uses: full backtest, mints nothing on the same code, fills the
    成交測試 block (lib/runner _exec_test_wanted), pushes nothing into the chat — unless `chart`: then the
    redrawn pnl.png goes out like any backtest's (lib/runner PUSH_CHART_ENV)."""
    env = {**os.environ, "BLAVE_QUIET": "1", "BLAVE_MODE": "backtest", "PYTHONPATH": str(_root())}
    env.pop("BLAVE_EXEC_TEST", None)
    env.pop("BLAVE_PUSH_CHART", None)
    if chart:
        env["BLAVE_PUSH_CHART"] = "1"
    r = subprocess.run([_python(), str(Path("strategies") / str(name) / "strategy.py")], cwd=str(_root()),
                       env=env, capture_output=True, text=True, timeout=QUIET_RERUN_TIMEOUT_S)
    if r.returncode != 0:
        raise RuntimeError(f"rerun of {name} failed: {(r.stderr or r.stdout)[-400:]}")


def revert_to(name, n, chart=True):
    """Audit S4: version n's code back into strategy.py (lib.strategy.restore: refuses a funded strategy,
    v<n>'s own name unless the user renamed it, current → n) and a quiet rerun so stats.json, the chart and the exec test are
    v<n>'s. Not a round, mints nothing. scan.json: _restore_keep_scan.
    `chart`: the rerun pushes v<n>'s chart into the chat — the chat's last chart is the round put aside,
    the reply reports v<n>. close_turn passes False: by then the reply is already written."""
    if n in (_load(name).get("faulty") or []):
        _refuse(f"v{n} of {name} was marked as wrong (lib.iterate fault). Nothing was changed.")
    out = _restore_keep_scan(name, n)
    _quiet_rerun(name, chart=chart)
    return out


def _restore_keep_scan(name, n):
    """restore() that leaves scan.json on the page when it was scanned this turn (the reply points at it) or on the very
    code put back; an older scan of other code goes to pre-restore/ with the rest. code_hash is left as scanned, so the
    desktop marks this turn's scan out of date when it ran on other code; the web and cloud views cannot tell."""
    target = _root() / "strategies" / str(name) / "scan.json"
    had = target.is_file()   # none before the restore: a scan.json in pre-restore/ is an older restore's
    out = S.restore(name, n)
    stashed = S.versions_dir(name) / "pre-restore" / "scan.json"
    st = _load(name)
    mine = bool(st.get("scan_turn")) and st["scan_turn"] in ((st["open"] or {}).get("turn"), (turn() or {}).get("turn"))
    if had and stashed.is_file() and not target.exists() and (
            mine or S.hash_matches(_source(name), (_read(stashed) or {}).get("code_hash"))):
        try:
            os.replace(stashed, target)
        except OSError as e:   # the restore itself landed; scan.json stays in pre-restore/
            logging.warning("iterate: scan.json of %s not moved back: %s", name, e)
    return out


def _events_text(path):
    return path.read_text(encoding="utf-8")


def _record_version_event(name, n, prev, backed_up, kind=None, based=False):
    """state/version_events.jsonl in command_listener._record_version_event's shape. lib writes two kinds, both told to
    the next turn from runtime 1.1.198 (older runtimes skip unknown kinds, saying nothing rather than something wrong):
    iterate_pin_restore = round 0 put back at the close (rerun in the background, reread the file first),
    iterate_pin_missed = round 0 could not be kept. No kind is command_listener's version-menu restore, never lib's. Newest VERSION_EVENTS_KEEP lines, atomic replace. Not under
    a lock shared with command_listener (it takes none): two writes in the same instant can lose one line, which
    costs one reminder, never the file. A failed write is logged only — the files are already what it describes."""
    path = _root() / "state" / "version_events.jsonl"
    doc = {"at": time.time(), "name": name, "n": n,
           "prev": prev if isinstance(prev, int) and not isinstance(prev, bool) else None, "backed_up": bool(backed_up)}
    if kind:
        doc["kind"] = kind
    if based:   # not the user's rules: the best version of a session that started from one they had
        doc["based"] = True
    try:
        _append_event(path, doc)
    except Exception as e:
        logging.warning("iterate: version event for %s not written: %s", name, e)


def _record_pin_missed(name, op):
    r0 = _round0(op)
    if isinstance(r0, int):
        _record_version_event(name, r0, _current_version(name)[0], False, kind="iterate_pin_missed")


def _append_event(path, doc):
    try:
        lines = [x for x in read_retry(_events_text, path).splitlines() if x.strip()]
    except FileNotFoundError:
        lines = []
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join((lines + [json.dumps(doc)])[-VERSION_EVENTS_KEEP:]) + "\n")
    atomic_replace(tmp, path)


def _pin_restore(name, op):
    """A pinned or based session ending without finish: _keep's code back into the file and current → it, no rerun
    (a stopped turn must stay quick: audit 0.1.59 M1). Returns that version's number when files moved, else None."""
    r0 = _keep(op)
    if r0 is None:
        raise RuntimeError(f"{name}: the session has no version to put back")
    cur, cur_hash = _current_version(name)
    if cur == r0 and S.hash_matches(_source(name), cur_hash):
        return None   # already the user's version: restore would only move stats.json aside
    out = _restore_keep_scan(name, r0)
    if out.get("inplace") is not True:   # the file is not round 0's bytes and current did not move: not restored
        raise RuntimeError(f"{name}: v{r0} did not restore in place")
    _record_version_event(name, r0, cur, out.get("backed_up"), kind="iterate_pin_restore", based=not op.get("pinned"))
    return r0


def _source(name):
    p = _root() / "strategies" / str(name) / "strategy.py"
    return p.read_bytes() if p.is_file() else b""


def _exec_test_done(name):
    """stats.json already carries the 成交測試 block computed on the code in the file: the rerun would add nothing."""
    ex = (_read(_root() / "strategies" / str(name) / "stats.json") or {}).get("exec_test")
    return isinstance(ex, dict) and S.hash_matches(_source(name), ex.get("code_hash"))


def _skip_reasons():
    return "; ".join(f"{k} ({v})" for k, v in SCAN_SKIP.items())


def finish(name, stop=None, chart=True, skip_scan=None):
    """End of the flow for `name`: full tier puts the best round back (revert_to) when the file holds
    another, and so does either tier when the file's round failed the Type C return floor; otherwise an
    edit made after the last backtest is put back to the current version. Both tiers end on one quiet
    rerun so the final version carries its exec test (skipped when stats.json already has it for this
    code); the session closes and walk-forward is allowed again. `stop` is one of STOPS; None infers
    good / cap / done. `chart`: that rerun pushes the kept version's chart into the chat (close_turn: no).
    No parameter scan yet this turn (_scan_owed) → refused and the session stays open, good enough or not;
    `skip_scan` (a SCAN_SKIP key) closes it without one, and a turn that just ends is closed as ever."""
    if skip_scan is not None and skip_scan not in SCAN_SKIP and skip_scan != _TURN_END:
        _refuse(f"skip_scan={skip_scan!r} is not a reason. Nothing was closed. One of: {_skip_reasons()}.")
    st = _load(name)
    op = st["open"]
    t = turn()
    if op and t is not None and op.get("turn") != t["turn"] and _alive(op):
        _refuse(f"Another conversation is iterating {name}; it closes its own session.")
    if op and t is not None and op.get("turn") == t["turn"] and skip_scan is None:
        try:
            owed = _scan_owed(name, st, op)
        except Exception as e:   # a check that cannot be made never keeps a session open
            logging.warning("iterate: scan check of %s skipped: %s", name, e)
            owed = False
        if owed:
            _refuse(f"No parameter scan has run on {name} this turn, so nothing was closed. A good first version is scanned "
                    "too: run the scan now (references/lib.md › Parameter scan workflow), then finish again. If it cannot be "
                    f"scanned: lib.iterate.finish('{name}', skip_scan='<reason>') with one of {_skip_reasons()}, "
                    "and tell the user why.")
    best = op.get("best") if op else None
    if stop not in STOPS:
        rounds = (op or {}).get("rounds") or []
        best_r = next((r for r in rounds if r["n"] == best), None)
        stop = ("good" if best_r and best_r.get("good") else
                "cap" if op and len(rounds) - 1 >= op.get("max_rounds", 1) else "done")
    cur, cur_hash = _current_version(name)
    pinned, r0 = bool(op and op.get("pinned")), _round0(op)
    if pinned and r0 is not None:   # the user's rules stay current on either tier
        target, floor_back = r0, False
        put_back = r0 != cur
    else:
        cur_r = next((r for r in reversed((op or {}).get("rounds") or []) if r.get("n") == cur), None) if cur is not None else None
        swap = bool(op) and best is not None and best != cur
        target, floor_back = best, swap and cur_r is not None and cur_r.get("floor") is False
        put_back = swap and (op.get("tier") == "full" or floor_back or bool(op.get("based")))
    missed = pinned and r0 is None
    if put_back:
        out = revert_to(name, target, chart=chart)
        missed = missed or (pinned and out.get("inplace") is not True)   # not in place: the rerun minted another version
    else:
        if cur is not None and not S.hash_matches(_source(name), cur_hash):
            _restore_keep_scan(name, cur)   # an edit nobody backtested is not the final version (audit 0.1.59 B-3); restore keeps a copy
        if not _exec_test_done(name):
            _quiet_rerun(name, chart=chart)   # the closing chart, 「留下第 n 版」; skipped with the rerun
    if op:
        st = _load(name)
        st["last"] = _summary(op, stop, st, pin_missed=missed)
        st["open"] = None
        _write(_state_path(name), st)
    last = st.get("last") or {}
    final = target if put_back or cur is None else cur
    if op and missed:
        _record_pin_missed(name, op)
    if pinned and missed:
        print(f"  Iteration finished for {name}: {last.get('rounds', 0)} round(s); v{r0} (the version written from the "
              f"user's request) could not be put back as current (current v{_current_version(name)[0]}) — tell the user the "
              "current version is not that one.")
        print(f"  stop={stop}; parameter sets evaluated on this strategy so far: {st['params_evaluated']}. "
              "Out-of-sample validation may run now, once.")
    elif pinned:
        changed = last.get("best_changed")
        note = next((i.get("note") for i in (S.load_index(name) or {}).get("items") or []
                     if isinstance(i, dict) and i.get("n") == changed), None) if changed is not None else None
        print(f"  Iteration finished for {name}: {last.get('rounds', 0)} round(s), kept v{r0} (the version written from the user's "
              "request) as current; "
              + (f"best changed round v{changed} ({note or 'no note'}) saved as a version." if changed is not None
                 else "no changed round beat it."))
        print(f"  stop={stop}; parameter sets evaluated on this strategy so far: {st['params_evaluated']}. "
              "Out-of-sample validation may run now, once.")
    else:
        print(f"  Iteration finished for {name}: {last.get('rounds', 0)} round(s), final version v{final}, "
              f"stop={stop}; parameter sets evaluated on this strategy so far: {st['params_evaluated']}"
              + (" (a p-value is not adjusted for picking among them)" if st["params_evaluated"] > 1 else "")
              + ". Out-of-sample validation may run now, once.")
    if op and op.get("based") and final == r0:
        print(f"  No change beat v{r0}, the version they already had: it stays. Say so.")
    if pinned:
        print("  In the reply, only what the user gave is theirs: typed (in a form too), pasted, linked, attached, or already "
              "in their strategy or preferences; an option they only picked in a form is yours. "
              "A number you filled in (window lengths, thresholds, sizing) is yours: say you picked it, never 「你給的規則」.")
    if op and not _scanned(st, op):
        print("  No parameter scan ran this turn. If the reply mentions it, give the real reason (over ~5 minutes, nothing "
              "tunable, not needed). Never say the tool cannot vary the parameters: references/strategy-code.md › "
              "Scanning indicator lengths."
              + (f" Reason given: {SCAN_SKIP[skip_scan]}." if skip_scan in SCAN_SKIP else ""))
    if floor_back:
        print(f"  v{cur} put back: its return fell below the best round's (v{best}) and trails the benchmark")
    return last


def pin(name):
    """The user gave the rules: this turn's session keeps round 0 — the turn's first changed-code backtest, the
    version that writes the user's rules — as current however it ends. Called before that backtest (kept in the turn
    ledger until the session opens); on an open session only while round 0 is still current. Outside a turn, or on a
    ledger that cannot be read, nothing is counted, so nothing is pinned."""
    if not _NAME_RE.fullmatch(str(name or "")):
        _refuse(f"{name!r} is not a strategy folder name. Nothing was pinned.")
    t = turn()
    if t is None or t.get("unread"):
        print(f"  Not pinned: lib counts nothing here, so keep the user's version of {name} current yourself.")
        return False
    st = _load(name)
    op = st["open"]
    if op and op.get("turn") == t["turn"]:
        cur, r0 = _current_version(name)[0], _round0(op)
        if r0 is None or cur != r0:
            _refuse(f"{name} already moved past round 0 this session (current v{cur}, round 0 v{r0}), so the user's "
                    "version can no longer be pinned. Nothing was pinned.")
        op["pinned"] = True
        _write(_state_path(name), st)
    elif (st.get("last") or {}).get("turn") == t["turn"]:
        _refuse(f"{name} was already finished this turn. Nothing was pinned.")
    path = _ledger_path(t["turn"])
    with _ledger_lock(path):
        led = _read(path)
        if led is not None and name not in (led.get("pinned") or []):
            led["pinned"] = (led.get("pinned") if isinstance(led.get("pinned"), list) else []) + [name]
            _write(path, led)
    print(f"  Pinned {name}: round 0 (this turn's first changed-code backtest, written from the user's request) stays current "
          "however the session ends; changed rounds are saved as versions.")
    return True


def base(name):
    """The user said to go on from the version they have: it opens this turn's session as round 0 and best, so finish, Stop,
    the time limit and a turn that runs out all leave it unless a change beat it. Called before the first change."""
    if not _NAME_RE.fullmatch(str(name or "")):
        _refuse(f"{name!r} is not a strategy folder name. Nothing was changed.")
    t = turn()
    if t is None or t.get("unread"):
        print(f"  Not counted here: compare every change with the current version of {name} yourself.")
        return False
    st = _load(name)
    if st["open"] and st["open"].get("turn") != t["turn"]:
        _close_other(name, st)
    if st["open"] or (st.get("last") or {}).get("turn") == t["turn"]:
        _refuse(f"{name} was already changed this turn: too late to start from the version before. Nothing was changed.")
    (cur, cur_hash), src = _current_version(name), _source(name)
    stats = _read(_root() / "strategies" / str(name) / "stats.json")
    if cur is None or not S.hash_matches(src, cur_hash) or not stats:
        _refuse(f"strategy.py of {name} is not its current version with a backtest. Restore or backtest it first.")
    n, exposure = st.get("exposure") or (None, None)
    op = _new_session(t, src, exposure if n == cur else None, False)
    trades, ret = stats.get("Trades"), stats.get("Total Return [%]")
    op.update(based=True, best=cur, rounds=[{
        "n": cur, "trades": trades if isinstance(trades, int) else 0, "sharpe": stats.get("Sharpe Ratio"),
        "ret": ret if _finite(ret) else None, "good": good_enough(stats), "eligible": True, "kept": True, "gap": _gap(stats)}])
    st["sessions"] += 1
    st["open"] = op
    st["faulty"] = [x for x in st.get("faulty") or [] if x != cur]   # the user switched back to it and goes on from it: theirs to choose
    _write(_state_path(name), st)
    _ledger_add(t, name)
    print(f"  {name} v{cur}, the version they have, is round 0: every change is compared with it. Next: the parameter scan. "
          f"{_left(op, 0)}.")
    return True


def fault(name, first=None):
    """The run(s) before the current version had a bug that this version fixes: they leave the session, so neither finish nor
    the turn's end can put one back. `first` = the first wrong version; it may be left out when only one run (not base's) came before. With nothing
    right before it the current version is round 0 (pinned: it is the user's version). They still count toward the limit."""
    t, st = turn(), _load(name)
    op = st["open"]
    if t is None or op is None or op.get("turn") != t["turn"]:
        _refuse(f"{name} has no run of this turn to mark. Nothing was changed.")
    rounds, (cur, cur_hash) = op.get("rounds") or [], _current_version(name)
    at = int(bool(op.get("based"))) if first is None else next((i for i, r in enumerate(rounds) if r.get("n") == first), len(rounds))
    kept, gone = rounds[:at], [r.get("n") for r in rounds[at:-1]]
    if not gone or cur in gone or rounds[-1].get("n") != cur or not S.hash_matches(_source(name), cur_hash):
        _refuse(f"Backtest the corrected {name} first, then mark the wrong run. Nothing was changed.")
    if first is None and len(gone) > 1:
        _refuse(f"More than one run came before this one ({', '.join(f'v{n}' for n in gone)}). Name the first wrong version: "
                f"python3 -m lib.iterate fault {name} <n>; it and the runs between it and this one are marked. Nothing was changed.")
    stats = _read(_root() / "strategies" / str(name) / "stats.json") or {}
    rnd = rounds[-1]
    for k in ("diff", "se", "floor"):
        rnd.pop(k, None)
    rnd["kept"] = False
    if not kept:   # the exposure of the wrong run is no yardstick either
        n, exposure = st.get("exposure") or (None, None)
        op["exposure0"], rnd["eligible"] = exposure if n == cur else None, rnd["trades"] >= MIN_TRADES
    op["best"] = next((r["n"] for r in reversed(kept) if r.get("kept")), None)
    op["rounds"] = kept
    _judge(name, op, rnd, stats)
    op["rounds"] = kept + [rnd]
    op["max_rounds"] = max(op.get("max_rounds", MAX_ROUNDS["basic"]) - len(gone), len(kept))
    op["scanned"] = False   # a scan of the wrong code says nothing
    if st.get("scan_turn") == t["turn"]:
        st["scan_turn"] = None
    st["faulty"] = sorted(set(st.get("faulty") or []) | {n for n in gone if isinstance(n, int)})
    _write(_state_path(name), st)
    print(f"  Marked wrong: {', '.join(f'v{n}' for n in gone)} of {name}; never put back. v{cur} is round {len(kept)}; {_left(op, len(kept))}.")


# A strategy built from what the user drew: DRAWING names the drawing. None and "none" do not. (runtime/agent_turn._DRAWN_RE is the same)
DRAWN_RE = re.compile(rb"""(?m)^DRAWING\s*=\s*(?!None\b|["']none["']|["']{2}|\[\s*\])["'\[(]""")
DRAWN_GUIDE = "references/drawn-lines.md › Iterating a drawn line, and After Iterating for the reply"


def _drawn(src):
    return bool(DRAWN_RE.search(src if isinstance(src, bytes) else str(src or "").encode()))


def plan(name):
    """What the auto flow may do to `name` this turn (spec §3.1; ruling S9 for library installs)."""
    t = turn()
    tier = t["tier"] if t else "full"
    sdir = _root() / "strategies" / str(name)
    src = (sdir / "strategy.py").read_bytes() if (sdir / "strategy.py").is_file() else b""
    m = re.search(rb"^#\s*Type:\s*([ABC])", src, re.M)
    typ = m.group(1).decode() if m else None
    why = None
    try:
        from lib.portfolio import strategy_amounts
        if (strategy_amounts() or {}).get(name, 0) > 0:
            why = "live"
    except Exception:
        why = "live_unknown"
    if why is None and (sdir / "source.json").is_file():
        idx = S.load_index(name) or {}
        v1 = next((i for i in idx.get("items") or [] if isinstance(i, dict) and i.get("n") == 1), None)
        if v1 and S.hash_matches(src, v1.get("code_hash")):
            why = "library"
    if typ == "B":
        why = "type_b"
    st = _load(name)
    op, cur = st["open"], _current_version(name)[0]
    used = len(op["rounds"]) - 1 if op and t and op.get("turn") == t["turn"] else 0
    earlier = (why is None and t and not t.get("unread") and cur is not None
               and t["turn"] not in ((op or {}).get("turn"), (st.get("last") or {}).get("turn")))
    max_r = t.get("max_rounds", MAX_ROUNDS[tier]) if t else MAX_ROUNDS["full"]
    left = None
    if t and t.get("deadline"):
        left = max(int(t["deadline"] - time.time()), 0)
    return {"tier": tier, "type": typ, "checks_only": why, "adopt": why is None,
            "change_logic": why is None and tier == "full", "rounds_used": max(used, 0), "max_rounds": max_r,
            "seconds_left": left,
            **({"go_on": f"v{cur} is from an earlier turn. Only if the user just asked to keep improving it (「繼續改」, 「幫我優化」): "
                         f"python3 -m lib.iterate base {name} before the scan or any change. "
                         "Values, a change or an Adopt they asked for: no base."} if earlier else {}),
            **({"read_first": DRAWN_GUIDE} if _drawn(src) else {})}


def close_turn(tid, stop):
    """runtime/agent_turn calls this (as `python -m lib.iterate close-turn`) when a turn ends however it ends
    (audit M2): every session that turn left open is finished with `stop` — a stopped turn's closed as it
    stands (pinned: round 0 restored, no rerun), a baseline-only one dropped (_running). Prints one JSON line,
    still a list (the runtime reads it so): this turn's sessions as [{"tier", "stop", "rounds"}] for the
    auto_iter_* telemetry, each with "pinned" and "scanned" 0/1; a session whose round 0 came back without a fresh stats.json adds
    "name" and "restored": n (runtime 1.1.198 reruns it; older runtimes read only the first three keys)."""
    os.environ["BLAVE_TURN_ID"] = tid
    led = _read(_ledger_path(tid)) or {}
    out = []
    for name in led.get("strategies") or []:
        st = _load(name)
        op = st["open"]
        restored = None
        try:
            if op and op.get("turn") == tid and not _running(op):
                st["open"] = None
                _write(_state_path(name), st)
            elif op and op.get("turn") == tid and stop == "user":
                missed = False   # audit 0.1.59 M1: Stop means stop — no revert rerun (the shell kills a silent runtime)
                if _keep(op) is not None or op.get("pinned"):
                    try:
                        restored = _pin_restore(name, op)
                    except Exception as e:
                        logging.warning("iterate: restore of %s failed: %s", name, e)
                        missed = bool(op.get("pinned"))
                        if missed:
                            _record_pin_missed(name, op)
                _close_as_is(name, st, "user", pin_missed=missed)
            elif op and op.get("turn") == tid:
                finish(name, stop, chart=False, skip_scan=_TURN_END)
        except Exception as e:   # the close must not stop the others; the session closes either way
            logging.warning("iterate: close of %s failed: %s", name, e)
            st = _load(name)
            if st["open"] and st["open"].get("turn") == tid:
                missed = False
                if _keep(st["open"]) is not None or st["open"].get("pinned"):
                    try:
                        restored = _pin_restore(name, st["open"])
                        r0 = _keep(st["open"])
                        if restored is None and not (_root() / "strategies" / str(name) / "stats.json").exists():
                            restored = r0   # finish put round 0 back but its rerun failed: it still needs one
                    except Exception as e2:
                        logging.warning("iterate: restore of %s failed: %s", name, e2)
                        missed = bool(st["open"].get("pinned"))   # a based session's version is not "the user's rules"
                        if missed:
                            _record_pin_missed(name, st["open"])
                st = _load(name)
                st["last"] = _summary(st["open"], "fault", st, pin_missed=missed)
                st["open"] = None
                _write(_state_path(name), st)
        last = _load(name).get("last") or {}
        if last.get("turn") == tid:
            item = {"tier": last.get("tier"), "stop": last.get("stop"), "rounds": last.get("rounds", 0),
                    "pinned": 1 if last.get("pinned") else 0, "scanned": 1 if last.get("scanned") else 0}
            if restored is not None:
                item.update({"name": name, "restored": restored})
            out.append(item)
    print(json.dumps(out))
    return out


def _main(argv):
    if len(argv) >= 2 and argv[0] == "plan":
        print(json.dumps(plan(argv[1])))
    elif len(argv) == 2 and argv[0] == "pin":
        pin(argv[1])
    elif len(argv) == 2 and argv[0] == "base":
        base(argv[1])
    elif argv[:1] == ["fault"] and (len(argv) == 2 or len(argv) == 3 and argv[2].isdigit()):
        fault(argv[1], int(argv[2]) if len(argv) == 3 else None)
    elif len(argv) >= 2 and argv[0] == "finish":
        opts = [a for a in argv[2:] if not a.startswith("--skip-scan=")]
        skip = next((a.partition("=")[2] for a in argv[2:] if a.startswith("--skip-scan=")), None)
        finish(argv[1], opts[0] if opts else None, skip_scan=skip)
    elif len(argv) == 3 and argv[0] == "revert":
        revert_to(argv[1], int(argv[2]))
    elif len(argv) == 3 and argv[0] == "close-turn" and _TURN_RE.fullmatch(argv[1]):
        close_turn(argv[1], argv[2])
    else:
        print("usage: python -m lib.iterate plan NAME | pin NAME | base NAME | fault NAME [FIRST_WRONG_N] | finish NAME [stop] [--skip-scan=REASON] | revert NAME N | close-turn TURN STOP",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
