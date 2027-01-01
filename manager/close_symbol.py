"""Close ONE perp position (one symbol, one side) on one venue.

    cd workspace && python3 manager/close_symbol.py --venue bingx --account bingx --symbol XRPUSDT --side long \\
        [--share blave|all] [--dry-run]
    a key of a strategy's own, no connected account's: instead of --account
        --key-name BINGX_API_KEY_XRP_V2 --secret-name BINGX_SECRET_KEY_XRP_V2 \\
        [--passphrase-name OKX_PASSPHRASE_X] [--demo-name BINGX_DEMO_XRP_V2]

For "close that one coin" requests. How much: without --share, what Blave opened, and only where that is all the account
holds on that side; anything else asks first (exit 5, nothing closed). `--share blave` closes Blave's part, `--share all`
the whole position — each once the user has said so. manager/flatten.py is the whole-account
panic button and trips the global HALT; this touches nothing but the named
symbol and never trips HALT (every other strategy keeps trading) — except a
close of unknown outcome on the generic key that cannot be parked (no id to
look it up by, or the park file cannot be written — lib/portfolio.park_or_halt). Under HALT it still closes: an explicit close
takes the guard's close pass (reduces only).

Keys: --account, or the .env NAMES, passed explicitly, and only those are used (an added account's
names are refused: --account <id>). Every other credential and demo flag of the venue is removed from the env the libs
see, so a missing name can never fall back to the main account — an agent's
hand-written `or env.get("BINGX_API_KEY")` did exactly that (uid 30979,
2026-09). No --demo-name = live endpoints, and the output says so.

Refusals (heuristic, no override flag): a live strategy whose files mention the
same symbol on the same key would re-open the position. Spot (`@spot`),
non-crypto-perp venues, and a symbol that also has an opposite-side position
(hedge mode — the symbol-wide cancel would strip its protection) are refused.

Cancels (regular + conditional) and the close go through lib/order_<venue>,
which already does broker attribution, guard and audit.

Lines that start with SAY are the words for the user (_SAY).

Exit: 0 closed and verified (sub-minimum dust may remain, printed) · 1 a step
failed, something is left, or conditional orders could not be listed ·
2 refused or the exchange could not be read, nothing changed · 4 no position on
that side, nothing sent · 5 nothing closed: the user is asked first (same codes as manager/stop_strategy.py).
"""
import argparse
import contextlib
import errno
import importlib
import json
import logging
import math
import os
import platform
import re
import subprocess
import sys
import time
import types
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# `--account <id>`: close on one exchange account of a machine with several (spec multi-account-per-host
# v3 §5.6) — its keys under their standard names (lib.accounts.read), its own book. Set before any lib
# module computes its per-account paths.
_acct_args = ([i for i, a in enumerate(sys.argv) if i and (a == "--account" or a.startswith("--account="))]
              if __name__ == "__main__" else [])
if _acct_args:
    _i = _acct_args[0]
    _acct = (sys.argv[_i].split("=", 1)[1] if "=" in sys.argv[_i]
             else sys.argv[_i + 1] if _i + 1 < len(sys.argv) else "")
    if len(_acct_args) > 1 or not re.match(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$", _acct):
        sys.stderr.write(f"close_symbol: --account needs one account id, got {_acct!r}\n")
        sys.exit(2)
    os.environ["BLAVE_ACCOUNT"] = _acct
for _p in (ROOT, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib.data import normalize_symbol  # noqa: E402
from lib import venue_traits  # noqa: E402

# half-updated workspace: an older lib/venue_traits.py (the update keeps one the user edited) has no
# venue_of — one exchange account per machine then
def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()
try:
    from lib import accounts  # noqa: E402
except ImportError:  # half-updated workspace: lib/accounts.py not landed yet, no allocations either
    accounts = None
from lib.venue_wiring import read_env  # noqa: E402
try:
    from lib.winreplace import load_json, read_retry  # noqa: E402
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

# shared with stop_strategy.py: 3 is its "no name matched"
OK, FAILED, REFUSED, NO_POSITION, ASK = 0, 1, 2, 4, 5

LOOK_AGAIN_S = (5.0, 11.0, 19.0)   # = manager/flatten: when each more read is, counted from the first
CONFIRM_GAPS_S = (0.0, 2.0, 3.0, 5.0)   # before each read after a close: an exchange may show the old size for 10 s
BOOK_LOCK_S = 60.0   # the longest wait to book a fill; past it the reconciler books it by its mark
_LOCK_HELD = (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK)   # flock's and msvcrt's answers while another process has it
CLOSE_LOCK_WAIT_S = 20.0   # the longest wait for another close of the same symbol
STALE_LEG_S = 300.0   # the marker of one market order (`#market`) older than this was left by a process that ended

# What the agent tells the user, (zh, en) or (zh, en, cn). Everything it says comes from here.
_SAY = {
    "more": ("{coin} {side_zh}共 {have}，其中 {mine} 是 Blave 開的。只平 Blave 的 {mine}，還是 {have} 全部平掉？",
             "Your {coin} {side} is {have}, and Blave opened {mine} of it. Close only Blave’s {mine}, or all {have}?"),
    "none": ("{coin} {side_zh} {have} 不是 Blave 開的。要全部平掉嗎？",
             "Blave didn’t open your {coin} {side} of {have}. Close all of it?"),
    "unclear": ("{coin} {side_zh}共 {have}，分不出哪些是 Blave 開的。要全部平掉嗎？",
                "Your {coin} {side} is {have}, and I can’t tell which part Blave opened. Close all of it?"),
    "waiting": ("上一筆平倉還不知道有沒有成交，這次沒有再平。",
                "The last close hasn’t been confirmed yet, so I didn’t send another."),
    "busy": ("Blave 正在平 {coin}，這次沒有再送。過 1 分鐘再跟我說一次。",
             "Blave is already closing {coin}, so I didn’t send another order. Ask me again in 1 minute."),
    "lock_unread": ("確認不了有沒有另一筆平倉在跑，這次沒有平。急的話請到交易所平。",
                    "I couldn’t check whether another close is running, so nothing was closed. If it’s urgent, close it on the exchange.",
                    "确认不了有没有另一笔平仓在跑，这次没有平。急的话请到交易所平。"),
    "position_unread": ("讀不到你的部位，這次沒有平。急的話請到交易所平。",
                        "I couldn’t read your position, so nothing was closed. If it’s urgent, close it on the exchange."),
    "position_old": ("讀不到最新的部位，這次沒有平。急的話請到交易所平。",
                     "I couldn’t read the latest position, so nothing was closed. If it’s urgent, close it on the exchange."),
    "position_old_cancelled": ("讀不到最新的部位，這次沒有平。{coin} 的委託已撤掉，停損沒有動。急的話請到交易所平。",
                               "I couldn’t read the latest position, so nothing was closed. Your open {coin} orders were cancelled, "
                               "and the stops were left alone. If it’s urgent, close it on the exchange."),
    "record_unread": ("讀不到 Blave 的紀錄，這次沒有平。急的話請到交易所平。",
                      "I couldn’t read Blave’s record, so nothing was closed. If it’s urgent, close it on the exchange."),
    "cancelled": ("{coin} 的委託已撤掉。", "Your open {coin} orders were cancelled."),
    "allocated": ("{names_zh}還在交易 {coin}，平掉會再開回來。把它從配置移除，Blave 就會平掉它開的 {coin}。",
                  "{names} still trades {coin} and would open it again. Remove it from your allocation and Blave will close the {coin} it opened."),
    "allocated_paused": ("{names_zh}還在交易 {coin}，平掉會再開回來。先把它從配置移除，再跟我說一次。",
                         "{names} still trades {coin} and would open it again. Remove it from your allocation, then ask me again."),
    "closed": ("{coin} {side_zh} {got} 已平掉。", "Closed your {coin} {side} of {got}."),
    "mine_closed": ("Blave 的 {got} 已平掉，你自己的 {rest} 還在。", "Closed Blave’s {got}. Your own {rest} is still open."),
    "orders_left": ("{coin} 還有 {n} 張停損或委託，我沒有動。裡面可能有 Blave 掛的，請到交易所看一下。",
                    "{coin} still has {n} stop or open orders that I left alone. Some may be Blave’s, so please check on the exchange."),
    "held_by_orders": ("你的平倉委託占住了數量，Blave 的 {mine} 只平了 {got}。先到交易所撤掉那些委託，再跟我說一次。",
                       "Your own closing orders hold part of the position, so only {got} of Blave’s {mine} was closed. "
                       "Cancel those orders on the exchange, then ask me again."),
    "held_by_orders_none": ("你的平倉委託占住了數量，Blave 的 {mine} 沒有平。先到交易所撤掉那些委託，再跟我說一次。",
                            "Your own closing orders hold the position, so none of Blave’s {mine} was closed. "
                            "Cancel those orders on the exchange, then ask me again."),
    "settling": ("{venue} 正在結算，暫時不收單。過幾分鐘再平一次。",   # designer kucoin-copy-2026-12-29 3.2, sentence 6
                 "{venue} is settling and isn’t taking orders. Close it again in a few minutes."),
    "region": ("{venue} 因地區限制不收單，部位還在。請自己到 {venue} app 平倉，只平掉 Blave 那一份。",   # = flatten._REGION_SAY
               "{venue} isn’t taking orders because of a region restriction, so the position is still open. Close it yourself in the {venue} app, Blave’s part only."),
    "region_whole": ("{venue} 因地區限制不收單，部位還在。請自己到 {venue} app 平倉。",
                     "{venue} isn’t taking orders because of a region restriction, so the position is still open. Close it yourself in the {venue} app."),
    "started": ("你按了啟動下單，剩下的 {rest} 沒有平。", "You started trading again, so the remaining {rest} was not closed."),
}

# lib/account_gateio + order_gateio accept both spellings
_HEADS = {"gateio": ("GATEIO", "GATE")}
_VENUE_WORDS = {"gateio": r"gateio|gate_io|gate\.io"}
_CRED_FIELDS = ("API_KEY", "SECRET_KEY", "API_SECRET", "PASSPHRASE", "DEMO")
_NOT_PERP = venue_traits.venues("perp", False)
_QUOTES = ("USDT", "USDC", "USD")
_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ADDED_KEY_RE = re.compile(r"([A-Za-z0-9]+)__A([0-9]{1,3})_.+", re.IGNORECASE)   # lib/accounts: an added account's .env names
_BELOW_MIN_RE = re.compile(r"\[order_reject:below_min_size\]")   # lib/reject_token.BELOW_MIN_SIZE
# libs whose get_open_orders already includes conditional orders
_CONDITIONAL_IN_REGULAR = {"order_bingx"}
# libs whose cancel_all_orders clears regular AND conditional orders
_CANCEL_ALL_COVERS_CONDITIONAL = {"order_bingx", "order_binance", "order_gateio", "order_bybit", "order_stockcoin", "order_bitget",
                                  "order_bitunix", "order_coinw", "order_kucoin"}
# code and config only — data dumps (.csv) and logs mention every symbol ever traded
_SCAN_EXT = (".py", ".json", ".yaml", ".yml", ".toml", ".txt", ".env", ".ini", ".cfg", ".conf")
_MAX_SCAN_BYTES = 2_000_000


class Refused(Exception):
    pass


def _say(what, sym, side, **n):
    zh, en, *cn = _SAY[what]
    coin = next((sym[:-len(q)] for q in _QUOTES if sym.endswith(q) and len(sym) > len(q)), sym)
    n = {k: f"{v:.10g}" if isinstance(v, float) else v for k, v in n.items()}
    n.update(coin=coin, side=side, side_zh="多單" if side == "long" else "空單")
    print(f"SAY zh: {zh.format(**n)}")
    print(f"SAY en: {en.format(**n)}")
    for text in cn:
        print(f"SAY cn: {text.format(**n)}")


def _heads(venue):
    return _HEADS.get(venue, (venue.upper(),))


def credential_names(env):
    """Credential-looking NAMES in .env — never values."""
    return sorted(k for k in env if re.search(r"API_KEY|SECRET|PASSPHRASE|DEMO", k))


def _added_account(env, venue, given, key_name):
    """(name, id) of the added exchange account (`binance__a2`) one of the names `given`, or the key itself, belongs to."""
    same_key = [k for k, v in env.items() if v and v == env.get(key_name)]
    for n in given + same_key:
        m = _ADDED_KEY_RE.fullmatch(n)
        if m:
            return n, f"{venue if m[1].upper() in _heads(venue) else m[1].lower()}__a{m[2]}"
    return None


def resolve_keys(env, venue, key_name=None, secret_name=None, passphrase_name=None,
                 demo_name=None):
    """(env the libs should see, key name in use, is_generic). Raises Refused.
    is_generic: the key is the venue's own {VENUE}_API_KEY — the account the
    reconciler, 交易歷史 and self-ledger track."""
    given = [n for n in (key_name, secret_name, passphrase_name, demo_name) if n]
    if venue == "paper":
        if given:
            raise Refused("paper has no keys — key/demo name flags do not apply")
        return dict(env), None, True
    added = _added_account(env, venue, given, key_name)
    if added:   # its close goes by that account's own book and strategies
        raise Refused(f"{added[0]} is the key of an exchange account added on the 自動下單 page — nothing closed. Run it again "
                      f"with --account {added[1]} and without the key names" + (f"; its demo flag there is --demo-name {_heads(venue)[0]}_DEMO" if demo_name else ""))
    heads = _heads(venue)
    if not key_name or not secret_name or (venue == "okx" and not passphrase_name):
        need = "--key-name, --secret-name" + (", --passphrase-name" if venue == "okx" else "")
        raise Refused(f"--account <id>, or {need}, required; credential names in .env: "
                      f"{credential_names(env) or 'none'}")
    for n in given:
        if not _ENV_NAME_RE.fullmatch(n):
            raise Refused(f"bad .env name: {n!r}")
    missing = [n for n in given if not env.get(n)]
    if missing:
        raise Refused(f"not in .env (no fallback): {', '.join(missing)}; credential names in "
                      f".env: {credential_names(env) or 'none'}")
    scoped = {k: v for k, v in env.items()
              if k not in given
              and not any(k == f"{h}_{f}" or k.startswith(f"{h}_{f}_")
                          for h in heads for f in _CRED_FIELDS)}
    scoped[f"{heads[0]}_API_KEY"] = env[key_name]
    scoped[f"{heads[0]}_SECRET_KEY"] = env[secret_name]
    if passphrase_name:
        scoped[f"{heads[0]}_PASSPHRASE"] = env[passphrase_name]
    # explicit value on every spelling: the libs fall back to os.environ only
    # when the env dict lacks the key
    for h in heads:
        scoped[f"{h}_DEMO"] = env[demo_name] if demo_name else "false"
    return scoped, key_name, key_name in {f"{h}_API_KEY" for h in heads}


def _scrub_process_demo(venue):
    for h in _heads(venue):
        os.environ.pop(f"{h}_DEMO", None)


def strategy_line_patterns(name):
    """Schedule lines / process command lines that run strategy <name>: the
    run_strategy.sh / wait_for_bar.py forms, and ANY reference to
    strategies/<name>/ or strategies/<name>.py (monitors like
    strategies/<name>/position_monitor.py are what the web delete's purge misses)."""
    n = re.escape(name)
    return [re.compile(r"run_strategy\.sh\s+['\"]?%s['\"]?(\s|$)" % n),
            re.compile(r"wait_for_bar\.py\s+['\"]?%s['\"]?(\s|$)" % n),
            re.compile(r"strategies[/\\]%s([/\\]|\.py\b)" % n)]


def schedule_lines(text):
    return [l for l in (text or "").splitlines() if l.strip() and not l.lstrip().startswith("#")]


def read_schedules():
    """Active schedule text: crontab, or schtasks' verbose rows on Windows
    (each row carries its Task To Run). Raises Refused when unreadable — a
    conflict check that can't see schedules must not wave the close through."""
    try:
        if platform.system() == "Windows":
            out = subprocess.run(["schtasks", "/query", "/v", "/fo", "csv", "/nh"],
                                 capture_output=True, text=True, errors="replace", timeout=30)
            if out.returncode != 0:
                raise Refused(f"schtasks query failed: {(out.stderr or '').strip()[:120]}")
            return out.stdout
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"cannot read schedules ({type(e).__name__}: {e})")
    if out.returncode != 0:
        if "no crontab" in (out.stderr or "").lower():
            return ""
        raise Refused(f"crontab -l failed: {(out.stderr or '').strip()[:120]}")
    return out.stdout


_ARGV0_RE = re.compile(r"^(.*[/\\])?(python[0-9.]*(\.exe)?|bash)$")


def read_processes():
    """ps text ('pid args' per line); '' on Windows (no ps)."""
    if platform.system() == "Windows":
        return ""
    out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=10)
    return out.stdout


def running_pids(name, ps_text):
    """PIDs of python/bash processes running <name> (argv[0] must be python or
    bash — an editor or `grep strategies/<name>/` never counts)."""
    pats = strategy_line_patterns(name)
    me = {os.getpid(), os.getppid()}
    pids = []
    for line in (ps_text or "").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        pid, args = int(parts[0]), parts[1]
        if pid in me or not _ARGV0_RE.match(args.split()[0]):
            continue
        if any(p.search(args) for p in pats):
            pids.append(pid)
    return sorted(pids)


def portfolio_members(cfg):
    """{strategy: exchange or None} — the key union the reconciler trades off
    (same as the runtime's delete guard: amounts | weights | exchanges). The
    exchange is the original account's id. With several accounts (`allocations`)
    the value is the set of account ids it has a cell on, 0 included: an account
    converging to flat still trades it. None: the config does not say where."""
    out = {}
    if not isinstance(cfg, dict):
        return out
    for key in ("amounts", "weights", "exchanges"):
        val = cfg.get(key)
        if isinstance(val, dict):
            for k in val:
                out.setdefault(k, None)
    ex = cfg.get("exchanges") if isinstance(cfg.get("exchanges"), dict) else {}
    amounts = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else {}
    allocations = cfg.get("allocations") if isinstance(cfg.get("allocations"), dict) else {}
    for k in out:
        route = ex.get(k) if isinstance(ex.get(k), str) and ex.get(k) else None
        cells = allocations.get(k) if accounts is not None and isinstance(allocations.get(k), dict) else {}
        # with cells, the page writes the original account's exchange for a strategy only another account trades too: its money tells
        out[k] = frozenset({*cells, *([route] if route and amounts.get(k) not in (None, 0) else [])}) if cells else route
    return out


def _routed_to(route, account):
    """A portfolio_members value names `account`."""
    return route == account or (isinstance(route, frozenset) and account in route)


def _elsewhere_on(route, venue, account):
    """A portfolio_members value names another account of `venue`, and not `account`."""
    return not _routed_to(route, account) and any(venue_of(a) == venue for a in ([route] if isinstance(route, str) else route or ()))


def canonical_symbol(symbol):
    sym = normalize_symbol(symbol or "")
    return sym[:-4] if sym.endswith("SWAP") and sym[:-4].endswith(_QUOTES) else sym


def symbol_regex(symbol):
    sym = canonical_symbol(symbol)
    for q in _QUOTES:
        if sym.endswith(q) and len(sym) > len(q):
            body = re.escape(sym[:-len(q)]) + r"[-_/]?" + q
            break
    else:
        body = re.escape(sym)
    return re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % body, re.IGNORECASE)


def _read_text(path):
    try:
        base = os.path.basename(path).lower()
        if not (base.endswith(_SCAN_EXT) or base.startswith(".env")) \
                or os.path.getsize(path) > _MAX_SCAN_BYTES:
            return ""
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return ""
    return "" if b"\0" in raw[:4096] else raw.decode("utf-8", errors="replace")


def strategy_sources(strategies_dir):
    """{name: concatenated text of every text file} for strategies/<name>/ and strategies/<name>.py."""
    out = {}
    if not os.path.isdir(strategies_dir):
        return out
    for entry in sorted(os.listdir(strategies_dir)):
        if entry.startswith((".", "TEMPLATE")) or entry == "__pycache__":
            continue
        full = os.path.join(strategies_dir, entry)
        if os.path.isdir(full):
            paths = []
            for d, dirs, files in os.walk(full):
                dirs[:] = [x for x in dirs if x != "__pycache__" and not x.startswith(".")]
                paths += [os.path.join(d, f) for f in files]
            name = entry
        elif entry.endswith(".py"):
            paths, name = [full], entry[:-3]
        else:
            continue
        out[name] = out.get(name, "") + "\n".join(_read_text(p) for p in paths)
    return out


def find_conflicts(strategies_dir, schedule_text, ps_text, members, venue, key_name, symbol,
                   is_generic, exclude=(), account=None):
    """(conflicting names, scanned names). Heuristic. A strategy conflicts when
    it is LIVE — a schedule line or a running python/bash process references it,
    or it is a portfolio member routed to this account (generic key only: the
    reconciler trades on it) — AND its files mention the symbol AND it is on the
    same key:
      named key → the literal key name appears;
      generic key → the generic name appears, or no key name of this venue
      appears but the files name the venue (order_<venue> / the venue word).
      Those are the original account's: for an added `account` (`binance__a2`)
      its files or its command line name that one, and only a member the config
      gives no exchange is still judged by the venue's names."""
    account = account or venue
    added = account != venue
    lines = schedule_lines(schedule_text)
    sym_re = symbol_regex(symbol)
    heads = "|".join(_heads(venue))
    generic_re = re.compile(r"(?<![A-Za-z0-9_])(%s)_API_KEY(?![A-Za-z0-9_])" % heads)
    other_key_re = re.compile(r"(?<![A-Za-z0-9_])(%s)_API_KEY_[A-Za-z0-9_]+" % heads)
    venue_re = re.compile(r"(?<![A-Za-z0-9])(%s)(?![A-Za-z0-9])" % _VENUE_WORDS.get(venue, re.escape(venue)),
                          re.IGNORECASE)
    account_re = re.compile(r"(?<![A-Za-z0-9])(%s|%s)__%s(?![0-9])" % (heads, re.escape(venue), re.escape(account.split("__")[-1])), re.IGNORECASE)
    sources = strategy_sources(strategies_dir)
    conflicts = []
    for name, src in sources.items():
        if name in exclude or not sym_re.search(src):
            continue
        pats = strategy_line_patterns(name)
        live = (any(p.search(l) for p in pats for l in lines)
                or bool(running_pids(name, ps_text)))
        route = members.get(name)
        if is_generic and _routed_to(route, account):
            # routing lives in portfolio_config, not in the strategy's files
            live = same_key = True
        elif is_generic and added and not (name in members and route is None):
            same_key = any(account_re.search(t) for t in
                           [src, *(l for l in [*lines, *(ps_text or "").splitlines()] if any(p.search(l) for p in pats))])
        elif is_generic:
            same_key = bool(generic_re.search(src)) or (
                not other_key_re.search(src) and not _elsewhere_on(route, venue, account) and bool(venue_re.search(src)))
        else:
            same_key = bool(re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
                                      % re.escape(key_name), src))
        if live and same_key:
            conflicts.append(name)
    return conflicts, sorted(n for n in sources if n not in exclude)


def load_members():
    import lib.portfolio as pf
    out = {}
    path = os.path.join("manager", "portfolio_config.json")
    try:
        out.update(portfolio_members(load_json(path)))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        # manager.py writes it non-atomically — unreadable may be mid-write
        raise Refused(f"portfolio config unreadable ({type(e).__name__}) — try again")
    saved = pf.load_portfolio_config()
    if os.environ.get("BLAVE_ACCOUNT"):   # that one is this account's view, without the others' cells: the page's own save has them
        saved = pf._load_ui_mirror()
    for k, v in portfolio_members(saved).items():
        if k not in out or v is not None:
            out[k] = v
    return out


def validate(venue, symbol, side):
    """Checks that need no network. Returns the canonical symbol."""
    if not _NAME_RE.fullmatch(venue or "") or venue != venue.lower():
        raise Refused("bad --venue (lowercase venue id, e.g. bingx)")
    if venue in _NOT_PERP:
        raise Refused(f"{venue} is not a crypto perp venue — close_symbol is perp only")
    if "@" in (symbol or ""):
        raise Refused("spot inventory (@spot) is not a perp position — close_symbol is perp only")
    if side not in ("long", "short"):
        raise Refused("--side must be long or short")
    sym = canonical_symbol(symbol)
    if not re.fullmatch(r"[A-Z0-9]{2,30}", sym):
        raise Refused("bad --symbol")
    if venue_of(venue) != venue:
        raise Refused(f"{venue} is an exchange account, not a venue: run it again with --venue {venue_of(venue)} --account {venue}")
    for kind in ("account", "order"):
        if not os.path.isfile(os.path.join("lib", f"{kind}_{venue}.py")):
            raise Refused(f"lib/{kind}_{venue}.py missing — venue not supported here")
    return sym


def load_venue(venue):
    return (importlib.import_module(f"lib.account_{venue_of(venue)}"),
            importlib.import_module(f"lib.order_{venue_of(venue)}"))


def _wait_s(ctx):
    # 30 s, and what this venue's chase reads its cancelled order for beyond lib/execute's 10 (_FILL_READ_MAX_S)
    return 20.0 + max(10.0, getattr(ctx.order, "FILL_READ_S", 10.0))


def _in_flight(ctx):
    """Blave's own orders on the symbol that are being sent now (lib/execute's markers; `BTCUSDT#market` is the reconciler's)."""
    from lib.execute import list_inflight
    return [m for m in list_inflight() if str(m.get("key") or "").split("#")[0] == ctx.sym]


def _left_behind(m):
    if "#" not in str(m.get("key") or ""):   # a TWAP or a chase goes on for longer
        return False
    try:
        at = datetime.fromisoformat(str(m.get("started_ts")))
        return (datetime.now(timezone.utc) - at).total_seconds() > STALE_LEG_S
    except (TypeError, ValueError):   # no telling: it would never end
        return True


def _drain(ctx):
    """Wait for those to end; the ones that did not."""
    end = time.time() + _wait_s(ctx)
    while _in_flight(ctx) and time.time() < end:
        if all(_left_behind(m) for m in _in_flight(ctx)):
            break
        time.sleep(1)
    return _in_flight(ctx)


def wait_inflight(ctx):
    if getattr(ctx, "share", "all") == "all":   # goes out over what is left, and says so
        from flatten import _wait_for_inflight
        return _wait_for_inflight(timeout_s=_wait_s(ctx), symbol=ctx.sym)
    return _drain(ctx) if ctx.generic else []   # another key's account: none of them are on it


class Ctx:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def prepare(venue, symbol, side, key_name=None, secret_name=None, passphrase_name=None,
            demo_name=None, exclude=()):
    """Everything that can refuse without touching the exchange. Any failure is
    a refusal: nothing has been changed yet."""
    try:
        return _prepare(venue, symbol, side, key_name, secret_name, passphrase_name,
                        demo_name, exclude)
    except Refused:
        raise
    except Exception as e:
        raise Refused(f"preparation failed ({type(e).__name__}: {str(e)[:200]}) — nothing changed")


def read_before_change(ctx, label):
    """read_state for a point where nothing has been changed yet: a failed read
    is a refusal (exit 2), not a half-done close."""
    try:
        return read_state(ctx, label)
    except Exception as e:
        _say("position_unread", ctx.sym, ctx.side)
        raise Refused(f"exchange read failed ({type(e).__name__}: {str(e)[:200]}) — nothing changed")


def _account_key_names(venue, key_name, secret_name, passphrase_name):
    """With --account (BLAVE_ACCOUNT): that account's keys, under the standard names its .env view
    gives them. Refused when it is not an account of `venue`, or names were passed as well."""
    account = os.environ.get("BLAVE_ACCOUNT")
    if not account:
        return key_name, secret_name, passphrase_name
    if venue_of(account) != venue:
        raise Refused(f"--account {account} is not a {venue} account")
    if key_name or secret_name or passphrase_name:
        raise Refused("--account names the keys itself — drop --key-name / --secret-name / --passphrase-name")
    env = read_env(".env")
    pairs = [(h, s) for h in _heads(venue) for s in (f"{h}_SECRET_KEY", f"{h}_API_SECRET") if env.get(f"{h}_API_KEY") and env.get(s)]
    head, secret = pairs[0] if pairs else (_heads(venue)[0], f"{_heads(venue)[0]}_SECRET_KEY")
    return f"{head}_API_KEY", secret, (f"{head}_PASSPHRASE" if env.get(f"{head}_PASSPHRASE") else None)


def _prepare(venue, symbol, side, key_name, secret_name, passphrase_name, demo_name, exclude):
    sym = validate(venue, symbol, side)
    key_name, secret_name, passphrase_name = _account_key_names(venue, key_name, secret_name, passphrase_name)
    env, key, generic = resolve_keys(read_env(".env"), venue, key_name, secret_name,
                                     passphrase_name, demo_name)
    members = load_members()
    conflicts, scanned = find_conflicts("strategies", read_schedules(), read_processes(),
                                        members, venue, key, sym, generic, exclude, _book_key(venue))
    if generic:   # a strategy that picks its symbols as it runs names none in its files: the last entry says who bought it
        try:
            entered = _last_entered(sym, _book_key(venue))
        except Exception as e:
            _say("record_unread", sym, side)
            raise Refused(f"Blave's order log cannot be read ({type(e).__name__}: {str(e)[:200]}) — nothing closed")
        conflicts += [n for n in entered if n in members and n not in conflicts and n not in exclude
                      and (members[n] is None or _routed_to(members[n], _book_key(venue)))]
    print(f"conflict check (heuristic — file text, schedules, processes, portfolio): "
          f"scanned {len(scanned)}: {', '.join(scanned) or 'none'}")
    if conflicts:
        ours = [n for n in conflicts if n in members]
        if ours:
            from lib import guard
            _say("allocated_paused" if guard.halted() else "allocated", sym, side,
                 names_zh="、".join(f"「{n}」" for n in ours), names=", ".join(f"“{n}”" for n in ours))
        raise Refused(f"live strategies trade {sym} on this key: {', '.join(conflicts)} — they "
                      f"would re-open it; stop them first (manager/stop_strategy.py) or, for "
                      f"下單設定 members, the user removes them on the web")
    _scrub_process_demo(venue)
    acct, order = load_venue(venue)
    print(f"key: {key}" + (" (generic key)" if generic and key else "") if key else "key: none (paper)")
    demo = env.get(f"{_heads(venue)[0]}_DEMO", "false")
    print(f"demo: {demo}" + ("" if demo_name else " (no --demo-name → live endpoints)"))
    return Ctx(venue=venue, sym=sym, side=side, env=env, key=key, generic=generic,
               acct=acct, order=order)


def _rows(positions, sym):
    if isinstance(positions, dict):  # agent-written libs sometimes return the reconciler shape
        positions = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in positions.items()]
    return [p for p in positions or []
            if canonical_symbol(str(p.get("symbol") or "")) == sym and float(p.get("size") or 0) > 0]


def _algo_rows(order, env, sym):
    """Conditional orders, or None when this lib cannot list them."""
    name = order.__name__.split(".")[-1]
    if name == "order_okx":
        return order.get_open_algo_orders(env, sym, ord_types=order.CLOSE_ALGO_ORD_TYPES) or []
    if hasattr(order, "get_open_algo_orders"):
        return order.get_open_algo_orders(env, sym) or []
    if name in _CONDITIONAL_IN_REGULAR:
        return []
    return None


def read_state(ctx, label):
    """(position rows, regular orders, conditional orders or None). Prints it all."""
    try:
        eq = ctx.acct.get_equity(ctx.env)
        print(f"[{label}] equity: {eq.get('equity') if isinstance(eq, dict) else eq}")
    except Exception as e:
        print(f"[{label}] equity read failed: {type(e).__name__}: {e}")
    rows = _rows(ctx.acct.get_positions(ctx.env), ctx.sym)
    print(f"[{label}] {ctx.sym} positions: " +
          (", ".join(f"{p.get('side')} {p.get('size')} @mark {p.get('mark_price')}" for p in rows)
           or "none"))
    regular = ctx.order.get_open_orders(ctx.env, ctx.sym) or []
    algo = _algo_rows(ctx.order, ctx.env, ctx.sym)
    print(f"[{label}] {ctx.sym} open orders: {len(regular)}")
    for o in regular:
        print(f"    order {_oid(o)} {o.get('side') or o.get('positionSide') or ''} {o.get('type') or ''}")
    if algo is None:
        print(f"[{label}] WARNING: {ctx.order.__name__} cannot list conditional orders")
    else:
        print(f"[{label}] {ctx.sym} conditional orders: {len(algo)}")
        for o in algo:
            print(f"    algo {_algo_id(o)} {o.get('ordType') or o.get('stop_order_type') or ''}")
    return rows, regular, algo


def _oid(o):
    return o.get("order_id") or o.get("orderId") or o.get("ordId") or o.get("id")


def _algo_id(o):
    return o.get("algoId") or o.get("algo_id") or o.get("order_id") or o.get("id")


def check_other_side(ctx, rows):
    other = [p for p in rows if p.get("side") != ctx.side]
    if other:
        raise Refused(f"{ctx.sym} also has a {other[0].get('side')} position on this account "
                      f"(hedge mode) — not touching it; close by hand on the exchange")


def _cancel(order, env, sym, regular, algo):
    """Returns False when some order kind could not be cancelled by this lib."""
    name = order.__name__.split(".")[-1]
    if name in _CANCEL_ALL_COVERS_CONDITIONAL:
        res = order.cancel_all_orders(env, sym)
        # a lib that reads back what still rests (orders_left) is believed over the cancel's reply;
        # None from it = the read-back failed, which proves nothing either
        if isinstance(res, dict) and "orders_left" in res:
            left = res["orders_left"]
            if left is None:
                raise RuntimeError("cancel-all sent but the open orders could not be read back — check them on the exchange")
            if left:
                raise RuntimeError(f"orders still open after cancel-all: {left} — cancel them on the exchange")
        return True
    for o in regular:
        order.cancel_order(env, sym, _oid(o))
    if not algo:
        return algo is not None
    if name == "order_paper":
        order.cancel_protective_orders(env, sym)
        return True
    if name == "order_okx":
        for o in algo:
            order.cancel_algo_order(env, sym, _algo_id(o))
        return True
    return False


def _user_close(fn):
    """{"user_close": True} when the lib names it — this script only runs on the user's request, so
    a paper TW stock closes now at the last price, session or not (as manager/flatten._user_close).
    Named only: a **kwargs lib could forward it to a venue."""
    import inspect
    try:
        return {"user_close": True} if "user_close" in inspect.signature(fn).parameters else {}
    except (TypeError, ValueError):
        return {}


def _outcome_unknown(ctx, e, cid):
    """The close's lib/unconfirmed.OrderOutcomeUnknown — an older lib's plain OrderNotConfirmed
    rebuilt as one with this close's ids — or None."""
    try:
        from lib import unconfirmed
    except ImportError:
        return None
    if isinstance(e, unconfirmed.OrderOutcomeUnknown):
        return e
    wrap = getattr(unconfirmed, "as_outcome_unknown", None)
    return wrap(e, ctx.venue, ctx.sym, cid) if wrap else None


def _book_key(venue):
    """With --account that account's id, else the venue's."""
    account = os.environ.get("BLAVE_ACCOUNT")
    return account if account and venue_of(account) == venue else venue


def _last_entered(sym, key):
    """The strategies whose order last added to the bot's `sym` on this book. Raises when the order log cannot be read."""
    import lib.portfolio as pf
    return read_retry(_entered, pf._ORDERS_LOG_PATH, sym, key)


def _entered(path, sym, key):
    import lib.portfolio as pf
    names = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if sym not in line or '"contributors"' not in line:
                    continue
                try:
                    row = json.loads(line)
                    if row.get("symbol") == sym and (row.get("account") or row.get("exchange")) in (None, key) \
                            and any(not leg.get("reduce_only") for leg in row.get("legs") or []):
                        names = pf._strategy_names(row.get("contributors")) or names
                except (ValueError, AttributeError):
                    continue
    except FileNotFoundError:
        pass
    return names


def _own_book(ctx):
    """The bot's book this close is on (_book_key). Raises when the book cannot be read."""
    import lib.portfolio as pf
    if not hasattr(pf, "book_ready"):
        return pf.ledger_positions()
    return pf.ledger_positions(_book_key(ctx.venue))


def _own_row(ctx, sym):
    """The book's row of `sym`; None = it cannot be read, asked again over a few seconds."""
    for wait in (0.5, 1.5, None):
        try:
            return _own_book(ctx).get(sym) or {}
        except Exception as e:
            logging.warning(f"close_symbol {sym}: Blave's book cannot be read ({type(e).__name__}: {e})")
            if wait:
                time.sleep(wait)
    return None


def _own_only():
    """Only the bot's own book is traded (lib.portfolio.own_positions_only); an older lib without it: the bare flag."""
    import lib.portfolio as pf
    cfg = pf.load_portfolio_config()
    own = getattr(pf, "own_positions_only", None)
    return own(cfg) if own else bool(cfg.get("self_ledger"))


def _book_share(ctx, sym, side, size, st=None):
    """(book cost of what this close may have taken, cap kwargs for park_or_halt): the bot's
    own row on that side; no row = (0, cap 0) — the account row was the user's. A row with no
    quantity caps in cost (book_cap_cost). `st` (whose): no more than what is still the bot's of it.
    Raises when the book cannot be read."""
    held = _held_back(ctx, st)   # before the row: a parked fill booked in between is then in the row alone
    book = _own_book(ctx)
    row = book.get(sym) or {}
    if row.get("side") != side:
        return 0.0, {"book_cap": 0.0}
    qty = None if row.get("legacy") else float(row.get("qty") or 0)
    cost = abs(float(row.get("size") or 0))
    if not qty:
        return cost, {"book_cap_cost": cost}
    cap = qty if st is None else _still_mine(st, row, held)
    return cost * min(1.0, float(size) / qty, cap / qty), {"book_cap": cap}


def _held_back(ctx, st):
    """The book cost the parked closes of unknown outcome still hold back of what whose() called 'waiting'; not this close's own
    mark, nor one that is booked by now. Raises when it cannot be read."""
    import flatten
    import lib.portfolio as pf
    if st is None or st.kind != "waiting":
        return 0.0
    rows, booked = _waiting(ctx, pf, _book_key(ctx.venue)), pf._booked_park_ids()
    return _reduces({pid: e for pid, e in rows.items() if pid != getattr(flatten, "_MARK", None) and pid not in booked})


def _reduces(waiting):
    return sum(abs(float(e.get("signed_diff") or 0)) for e in waiting.values() if e.get("reduce_only"))


def _still_mine(st, row, held):
    """How much of a close comes off the bot's book: what whose() found to be the bot's, less what went off the row since. Where
    a parked close held some back (`held`, _held_back): the row less what is still held, for that close may be booked by now."""
    import flatten
    now = float(row.get("qty") or 0) if row.get("side") == st.side and not row.get("legacy") else 0.0
    if st.kind == "waiting" and st.mine is not None:
        return float(f"{now * flatten._unparked_share(row.get('size'), held):.12g}")
    return now if st.mine is None else float(f"{max(0.0, min(now, st.mine - max(0.0, st.qty - now))):.12g}")


def _number(v):
    """float(v) when it is a finite number, else None."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _unknown_no_ids(msg):
    """An order outcome unknown with no ids (parked as manual: never queried, HALT); None on a
    workspace without lib/unconfirmed (_park_close then HALTs)."""
    try:
        from lib.unconfirmed import OrderOutcomeUnknown
    except ImportError:
        return None
    return OrderOutcomeUnknown(msg)


def _park_close(ctx, sym, side, size, u, st=None):
    """Park a close of unknown outcome on the generic key (lib/portfolio.park_or_halt). The book
    unreadable, or a lib/portfolio that cannot cap the booking: HALT instead — a park without
    the book's share would book the user's part of the fill as the bot's."""
    import inspect
    import lib.portfolio as pf
    try:
        if u is None:
            raise RuntimeError("lib/unconfirmed missing")
        cost, cap = _book_share(ctx, sym, side, size, st)
        params = inspect.signature(pf.park_or_halt).parameters
        if not all(k in params for k in cap):
            raise RuntimeError("lib/portfolio predates capped parks")
    except Exception as err:
        logging.error(f"close_symbol {sym}: not parked ({type(err).__name__}: {err}) — HALT")
        from lib import guard
        tag = getattr(pf, "UNPARKED_TAG", "[order_unconfirmed_unparked]")
        try:
            guard.trip_halt(f"{tag} {sym}: a close's outcome is unknown and Blave cannot track it "
                            f"— check the position, tell the agent what filled"[:200], "close_symbol",
                            unconfirmed={"symbol": sym, "park_id": None})
        except Exception as e:  # the in-memory flag is set first (lib/guard)
            logging.error(f"close_symbol {sym}: HALT for the unparked close did not persist: {e}")
        return "halted"
    return pf.park_or_halt(sym, ctx.venue, u, (-1.0 if side == "long" else 1.0) * cost, True,
                           sign=-1 if side == "long" else 1, **cap)


# what is done, by --share and whose the position is (whose)
_ACTS = {None: {"whole": "direct", "same": "direct", "more": "ask", "none": "ask", "unclear": "ask", "waiting": "ask"},
         "blave": {"whole": "direct", "same": "direct", "more": "blave", "none": "refuse", "unclear": "refuse", "waiting": "refuse"},
         "all": dict.fromkeys(("whole", "same", "more", "none", "unclear", "waiting"), "all")}


def _size_on(rows, side):
    return float(sum(float(p.get("size") or 0) for p in rows if p.get("side") == side))


def _held_now(ctx):
    return _size_on(_rows(ctx.acct.get_positions(ctx.env), ctx.sym), ctx.side)


def _waiting(ctx, pf, key):
    """{id: the order} of the parked ones of unknown outcome on the symbol. Raises when the file cannot be read."""
    u = getattr(pf, "_unconfirmed", None)
    if u is None:
        return {}
    rows, booked, others = u.load(), pf._booked_park_ids(), getattr(pf, "_other_accounts_park", lambda e: False)
    return {pid: e for pid, e in rows.items() if isinstance(e, dict) and e.get("key") == ctx.sym
            and e.get("venue") in (key, venue_of(key), None) and not others(e) and not (e.get("sending") and pid in booked)}


def _can_tell(pf, flatten):
    """Is every file this takes to tell whose it is here (an update lands them one at a time)?"""
    return (all(hasattr(pf, n) for n in ("left_by_hand", "lost_at_close", "agreed_own", "book_ready", "_not_told_apart", "_follow_doc", "_same_qty"))
            and hasattr(getattr(pf, "_unconfirmed", None), "release_sending") and hasattr(flatten, "NotSent"))


def whose(ctx, have):
    """Whose the `have` on that side is: `kind` 'same' (all of it Blave's), 'more' (`mine` of it), 'none', 'whole' (the
    `"self_ledger": false` opt-out: the account is the bot's), 'waiting' (an order of unknown outcome is parked) or 'unclear'
    (`mine` None). `row`, `qty`: the book's; `have` is the last read where it was read again. Raises Refused: a record of
    Blave's cannot be read."""
    st = types.SimpleNamespace(kind="unclear", have=have, mine=None, row={}, qty=0.0, side=ctx.side, since=0.0, fired=None, was=None)
    if not ctx.generic:   # another key's account is in no book
        return st
    try:
        _whose(ctx, st)
    except Exception as e:
        raise Refused(f"Blave's record cannot be read ({type(e).__name__}: {str(e)[:200]}) — nothing closed") from e
    return st


def _whose(ctx, st):
    import flatten
    import lib.portfolio as pf
    key, sym, row = _book_key(ctx.venue), ctx.sym, _own_book(ctx).get(ctx.sym) or {}
    on_side, sized = row.get("side") == ctx.side, not row.get("legacy")
    st.row, st.qty = row, float(row.get("qty") or 0) if on_side and sized else 0.0
    waiting = _waiting(ctx, pf, key)
    if _stops_follow(ctx, st):
        from lib.venue_wiring import _epoch
        st.since = _epoch((pf.ledger_book(key).get(sym) or {}).get("since"))
    if not _own_only():
        st.kind, st.mine = "whole", st.have
        return
    if waiting:
        st.kind, st.mine = "waiting", st.qty * flatten._unparked_share(row.get("size"), _reduces(waiting)) if st.qty else None
        return
    if not _can_tell(pf, flatten) or not pf.book_ready(pf.load_portfolio_config()) or sym in pf._not_told_apart(pf._follow_doc(key), key, {sym})[1]:
        return
    if not on_side or sized and not st.qty:
        st.kind, st.mine = "none", 0.0
        return
    if not sized or row.get("netted"):
        return
    left = st.qty
    if _stops_follow(ctx, st):   # what its stops closed; they stay on while the user is asked
        st.fired, unknown = ctx.order.stopped_out(ctx.env, sym, ctx.side, st.since, wait=True)
        if unknown:
            return
        left = float(f"{max(0.0, left - st.fired):.12g}")
    if left > 0:
        left = _left_of(ctx, pf, key, {**row, "qty": left, "size": float(row["size"]) * left / st.qty}, st)
    if left is None:
        return
    st.mine = left
    st.kind = "none" if left <= 0 else "more" if st.have > left and not pf._same_qty(st.have, left, False) else "same"


def _left_of(ctx, pf, key, row, st):
    """What is left of the bot's book `row` once what the user closed by hand is off it, told as manager/flatten does; None =
    whose the rest is cannot be told."""
    qty, sym = row["qty"], ctx.sym
    left = pf.left_by_hand(key, sym, row, st.have)
    if left is not None and left < qty:
        return left
    why = pf.lost_at_close(key, sym, row, st.have)
    if why == "lost":
        was, began = st.have, time.time()
        for at in LOOK_AGAIN_S:
            time.sleep(max(0.0, began + at - time.time()))
            try:
                now = _held_now(ctx)
            except Exception as e:
                logging.warning(f"close_symbol {sym}: the position was not read again ({type(e).__name__}: {e})")
                was = None   # two in a row
                continue
            why = pf.lost_at_close(key, sym, row, now) if now > 0 else "unread"
            if why is None:   # the read before was behind
                st.have = now
                break
            if why == "lost" and was is not None and abs(now - was) <= max(1e-9, 1e-6 * now):
                st.have, left = now, pf.left_by_hand(key, sym, row, now, sure=True)
                return qty if left is None else left
            was = now
        else:
            return None
    if why:
        return None
    if st.have < qty and not pf._same_qty(st.have, qty, False):
        own = pf.agreed_own(key, sym, row)
        if own is None or own is False or own > 1e-9:
            return None
    return qty


_ASKED_PATH = os.path.join("state", "close_symbol_asked.json")
_ASKED_LOCK_PATH = os.path.join("state", "close_symbol_asked.lock")
_ASKED_LOCK_WAIT_S = 5.0
_ASKED_KEEP = 200
_ANY = "*"   # in place of a question: this turn may have asked anything


def _what(ctx):
    return f"{_book_key(ctx.venue)} {ctx.key} {ctx.sym} {ctx.side}"


def _asked():
    """[[turn, what the user was asked about in it], …], oldest first. None = there is a file and it cannot be read."""
    try:
        rows = load_json(_ASKED_PATH)
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None
    ok = isinstance(rows, list) and all(isinstance(r, list) and len(r) == 2 for r in rows)
    return rows if ok else None


def _turn():
    """The agent turn this runs in, None outside one. An older runtime's Telegram turn has no BLAVE_TURN_PID; every turn has the id."""
    return os.environ.get("BLAVE_TURN_PID") or os.environ.get("BLAVE_TURN_ID")


def _note_asked(ctx):
    """Kept for the agent turn this runs in; outside one there is none to keep."""
    turn = _turn()
    if not turn:
        return
    import lib.portfolio as pf
    new = [[turn, _what(ctx)]]
    try:
        with contextlib.ExitStack() as held:
            try:
                held.enter_context(pf._file_lock(_ASKED_LOCK_PATH, _ASKED_LOCK_WAIT_S))
            except (OSError, AttributeError):   # written without it, over what another close of this turn may be writing
                new.append([turn, _ANY])
            rows = _asked()
            if rows is None:
                rows = []
                new.append([turn, _ANY])
            rows = (rows + [r for r in new if r not in rows])[-_ASKED_KEEP:]
            tmp = f"{_ASKED_PATH}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rows, f)
            pf.atomic_replace(tmp, _ASKED_PATH)
    except OSError as e:
        logging.warning(f"close_symbol: that the user was asked was not noted ({e})")


def check_answered(ctx, share):
    """The answer to a question comes in the user's next message: `--share all` in the turn that asked is the agent's own.
    A record that cannot be read may hold that question: refused for the rest of this turn, written anew for the next."""
    turn = _turn()
    if share != "all" or not turn:
        return
    rows = _asked()
    if rows is None:
        _note_asked(ctx)
    elif [turn, _what(ctx)] in rows:
        raise Refused(f"the user was asked about {ctx.sym} in this same turn and has not answered yet — nothing closed; "
                      f"end the turn with the question")
    if rows is None or [turn, _ANY] in rows:
        raise Refused(f"what the user was asked in this turn cannot be read, so {ctx.sym} may still wait for an answer — nothing "
                      f"closed; run it without --share, put its question to the user and end the turn")


def judge(ctx, have, share, busy=(), cancelled=False):
    """(whose the position is, what to do: 'direct' | 'blave' | 'all' | 'ask'). What it asks is said and noted. Raises Refused.
    busy: Blave's orders on the symbol that did not end (wait_inflight). cancelled: the open orders are off already, which is
    said before a question: the question comes last."""
    def tell(what, **n):
        if cancelled:
            _say("cancelled", ctx.sym, ctx.side)
        _say(what, ctx.sym, ctx.side, **n)

    try:
        st = whose(ctx, have)
    except Refused as e:
        tell("busy" if _is_held(e) else "record_unread")
        raise
    act = _ACTS[share][st.kind]
    if act != "all" and busy:
        if not all(_left_behind(m) for m in busy):
            tell("busy")
            raise Refused(f"an order of Blave's on {ctx.sym} is on its way — nothing closed")
        st.kind, st.mine, act = "unclear", None, "ask"
    if act == "refuse" and st.kind == "waiting":
        tell("waiting")
        raise Refused(f"an order on {ctx.sym} of unknown outcome is parked — nothing closed")
    if act in ("ask", "refuse"):
        tell("unclear" if st.kind == "waiting" else st.kind, have=st.have, mine=st.mine)
        _note_asked(ctx)
        if act == "refuse":
            raise Refused(f"--share blave: what Blave opened of {ctx.sym} is {'0' if st.kind == 'none' else 'not known'} — nothing closed")
        print("nothing closed — put the SAY question to the user and end the turn; their answer decides --share")
    return st, act


def asks_first(ctx, rows, share):
    """manager/stop_strategy, before it stops anything: would the close ask? Raises Refused."""
    check_answered(ctx, share)
    have = _size_on(rows, ctx.side)
    return bool(have) and judge(ctx, have, share)[1] == "ask"


def _is_stop(ctx, o):
    """Is a row of get_open_orders a stop, or may it be one? Most libs list those apart; these mix them in, or it is not known."""
    if "is_trigger" in o:
        return bool(o["is_trigger"])
    if ctx.order.__name__.split(".")[-1] in _CONDITIONAL_IN_REGULAR or venue_of(ctx.venue) not in venue_traits.TRAITS:
        return str(o.get("type") or o.get("ordType") or o.get("orderType") or "").upper() not in ("LIMIT", "MARKET")
    return False


def _cancel_regular(ctx, regular):
    """The open orders that are no stop, one by one: (any cancelled, did each go through)."""
    from lib.portfolio import _record_order_error
    went, ok = False, True
    for o in regular:
        if _is_stop(ctx, o):
            continue
        try:
            ctx.order.cancel_order(ctx.env, ctx.sym, _oid(o))
            went = True
        except Exception as e:
            print(f"cancel failed: {type(e).__name__}: {e}")
            _record_order_error(ctx.sym, ctx.venue, f"close_symbol cancel: {e}")
            ok = False
    return went, ok


def _cancel_own_stops(ctx):
    """The stops Blave placed on this leg, once its part is closed; the user's stay. False = one is left, or it is not known.
    Where Blave's cannot be told from the user's nothing is cancelled (True): the count is said."""
    import inspect
    from lib import venue_wiring
    order, rows = ctx.order, getattr(venue_wiring, "own_stop_rows", lambda *_: [])

    def ids():
        if hasattr(order, "own_stop_ids"):
            return order.own_stop_ids(ctx.env, ctx.sym, ctx.side)
        return list(dict.fromkeys(_algo_id(o) for o in rows(ctx.env, ctx.venue, order, ctx.sym, ctx.side)))
    try:
        left = ids()
        if not left:
            return True
        by_symbol = "symbol" in inspect.signature(order.cancel_algo_order).parameters
        for oid in left:
            order.cancel_algo_order(ctx.env, ctx.sym, oid) if by_symbol else order.cancel_algo_order(ctx.env, oid)
        for wait in (0, 1, 2):
            time.sleep(wait)
            left = ids()
            if not left:
                return True
    except Exception as e:
        print(f"cancelling Blave's stops failed: {type(e).__name__}: {e}")
        return False
    print(f"WARNING: Blave's stops {left} are still open")
    return False


def _stops_follow(ctx, st):
    return ctx.generic and st.row.get("side") == ctx.side and hasattr(ctx.order, "stopped_out") \
        and venue_traits.has(venue_of(ctx.venue), "stops_follow_book")


def _less_fired(st, fired):
    """What the bot's stops closed since the last look is no part of what is still to close of its own."""
    if st.mine is not None and st.fired is not None:
        st.mine, st.fired = max(0.0, st.mine - max(0.0, fired - st.fired)), max(st.fired, fired)


def _stops_back(ctx, st):
    if _stops_follow(ctx, st):
        ctx.order.put_back_unclosed(ctx.env, ctx.sym, ctx.side)   # never raises; only what the close did not take


def _unmark():
    import flatten
    getattr(flatten, "_drop_mark", lambda: None)()


def _why_not_sent(e):
    """What stopped the order as it was leaving (manager/flatten.NotSent), also under a lib's own exception; None = it was not stopped."""
    import flatten
    seen = set()
    while e is not None and id(e) not in seen:
        if isinstance(e, getattr(flatten, "NotSent", ())):
            return e.why
        seen.add(id(e))
        e = e.__cause__ or e.__context__
    return None


def _send(ctx, st, size, note, look=None):
    """One reduce-only close of `size`: (what became of it, the lib's answer): 'closed' | 'unknown' (parked, or said) |
    'nothing' (not sent) | 'failed' (then what it raised). `note` is printed where the position is left open. On the generic key the order is in the
    parked-order file from right before it leaves until its fill is booked (manager/flatten._arm_mark); `look` then has the
    last word, by raising flatten.NotSent. No lock is held meanwhile: other symbols' orders can park."""
    import inspect
    import flatten
    from lib.portfolio import _record_order_error
    sym, side, order = ctx.sym, ctx.side, ctx.order
    cid = f"csym{datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}"
    arm = getattr(flatten, "_arm_mark", None)
    if ctx.generic and arm and "look" in inspect.signature(arm).parameters:
        try:
            cost, cap = _book_share(ctx, sym, side, size, st)
        except Exception as e:
            if look:
                raise flatten.NotSent("record") from e
            cost, cap = 0.0, {"book_cap": 0.0}
        if not look and _in_flight(ctx):
            cap = {"book_cap": 0.0}   # beside the reconciler's own close: found later, none of this one is taken off the book
        arm(ctx.venue, order, sym, sym, -1 if side == "long" else 1, cost, look=look, **cap)
    try:
        if look:
            look()   # a lib that does not announce its orders (order_attempt) never gets to the mark
        result = order.close_position_partial(ctx.env, sym, side, size, client_order_id=cid, **_user_close(order.close_position_partial))
    except Exception as e:
        if _why_not_sent(e):
            _unmark()
            raise flatten.NotSent(_why_not_sent(e)) from e
        u = _outcome_unknown(ctx, e, cid)
        if u is None:
            _unmark()
            print(f"close failed: {type(e).__name__}: {e}")
            print(note)
            settling = getattr(flatten, "settling_row", lambda *_, **__: None)(ctx.venue, e, whole=getattr(ctx, "share", None) == "all")
            if settling:
                _say(settling[1]["still_booked"] + ("_whole" if settling[1].get("whole") else ""), sym, side, venue=venue_traits.get(venue_of(ctx.venue), "label") or ctx.venue)
            say, extra = settling or (e, None)
            _record_order_error(sym, ctx.venue, f"close_symbol: {say}", extra)
            return "failed", e
        return _not_known(ctx, st, size, u, f"outcome unknown: {e}", "close outcome unknown — it may have filled")
    if result is False:
        # the lib sent nothing (nothing closable on that leg, or below the minimum):
        # the position may still be there — never report it closed
        _unmark()
        print(f"close not sent: the venue lib found nothing to close on {side} {sym} {size} "
              f"(or it is below the minimum) — check the position")
        print(note)
        _record_order_error(sym, ctx.venue, f"close_symbol: {side} {sym} close not sent (nothing closable)")
        return "nothing", None
    r = result if isinstance(result, dict) else {}
    print(f"closed {side} {sym} {size}: avg_price={r.get('avg_price')} executed_qty={r.get('executed_qty')}")
    if r.get("executed_qty") is not None and _number(r["executed_qty"]) is None:
        # how much closed is not a number: an outcome unknown with nothing to look it up by —
        # parked as manual + HALT, never booked as read (spec reconciler-bad-files §2.2)
        msg = f"the close's executed_qty {r['executed_qty']!r} is not a number"
        return _not_known(ctx, st, size, _unknown_no_ids(msg), msg, f"close outcome unknown ({msg})")
    return "closed", r


def _not_known(ctx, st, size, u, why, said):
    from lib.portfolio import _record_order_error
    sym, side = ctx.sym, ctx.side
    logging.warning(f"close_symbol {sym}: {why}")
    if ctx.generic:
        # the account the book tracks: parked like any other close of unknown outcome (lib/portfolio.park_or_halt),
        # booked once the venue answers — at most the bot's own share, held back at its cost
        got = _park_close(ctx, sym, side, size, u, st)
        _unmark()   # that one stands in its place
        print(f"{said}; {got}. Check the {side} {sym} position on the exchange; do not close it again by hand")
    else:
        # a named key's account is not the book's: nothing would ever look it up
        print(f"{said}. Check the {side} {sym} position on the exchange; do not close it again by hand")
        _record_order_error(sym, ctx.venue, "平倉結果不明，可能已成交。先到交易所核對部位，不要再平。")
    return "unknown", None


def _filled(size, r):
    return float(size if r.get("executed_qty") is None else r["executed_qty"])


def _leg(ctx, st, was, size, r, price):
    """The close's leg: the bot's part first, what filled past it was the user's and comes off no book. was: the row now, None = not read."""
    import lib.portfolio as pf
    side, sign = ctx.side, -1.0 if ctx.side == "long" else 1.0
    got, px = _filled(size, r), _number(r.get("avg_price"))   # a price that is not a number is no price
    whole = round(got * (px or price), 2)
    leg = {"signed_diff": sign * whole if whole else None, "reduce_only": True, "exchange": ctx.venue, "by_user": True}
    if px is not None:
        leg["fill_price"] = r["avg_price"]
    if r.get("executed_qty") is not None:
        leg["executed_qty"] = r["executed_qty"]
    if hasattr(pf, "_venue_leg_fields"):
        leg.update(pf._venue_leg_fields({**r, "exchange": ctx.venue}))
    if was is None:
        leg.update(signed_qty=0.0, signed_diff=None)   # whose it was is not known: the book stands
    elif was.get("side") == side and was.get("legacy"):   # a row with no quantity: by its cost
        leg["signed_diff"] = sign * min(whole, abs(float(was.get("size") or 0)))
    else:
        cut = min(got, _still_mine(st, was, _held_back(ctx, st)))
        leg["signed_qty"] = sign * cut if cut else 0.0
        if cut:
            leg["signed_diff"] = round(sign * cut * (px or price), 2)
        else:
            leg["user_closed"] = got
    return leg


def _book(ctx, st, size, r, price):
    """Write the close into the book. True = it is there. Under the parked-order file's lock, and once: the reconciler may
    have found the fill by its mark. Where it cannot be written the mark stays, and the reconciler books it by that."""
    import flatten
    import lib.portfolio as pf
    from lib import guard
    sym, pid = ctx.sym, getattr(flatten, "_MARK", None)
    try:
        with pf._unconfirmed._locked(BOOK_LOCK_S) if pid else contextlib.nullcontext():
            if pid and pid in pf._booked_park_ids():
                _unmark()
                return True
            was = st.was = _own_row(ctx, sym)
            if was is None and pid:
                raise OSError("Blave's book cannot be read")
            leg = _leg(ctx, st, was, size, r, price)
            entry = {"action": "SELL" if ctx.side == "long" else "BUY", "symbol": sym, "signed_diff": leg["signed_diff"],
                     "exchange": ctx.venue, "asset_spec": None, "contributors": [], "legs": [leg]}
            if pid:
                pf._append_reconciler_log({**entry, "unconfirmed_park_id": pid}, strict=True)
            else:
                pf._append_reconciler_log(entry)
            _unmark()
    except Exception as e:
        if hasattr(guard, "on_order_attempt"):
            guard.on_order_attempt(None)
        logging.error(f"close_symbol {sym}: the fill was not booked: {type(e).__name__}: {e}")
        print(f"WARNING: {sym} closed, but the fill is not in Blave's book yet — the next rounds book it")
        pf._record_order_error(sym, ctx.venue, f"close_symbol: closed, but the fill is not in Blave's book yet ({e}) — the next rounds book it")
        return False
    if was is None:
        print(f"WARNING: {sym} closed, but Blave's book cannot be read, so nothing was taken off it — "
              f"the next rounds compare it with the account")
        pf._record_order_error(sym, ctx.venue, "close_symbol: closed, but Blave's book cannot be read — nothing was "
                                               "taken off it; the next rounds compare it with the account")
        return False
    return True


class _Ends(Exception):
    """No further order of this close leaves (_close_parts): what became of the last one as _send says it, and the lib's answer."""

    def __init__(self, how, r=None, why=None):
        super().__init__(why or how)
        self.how, self.r, self.why = how, r, why


def _close_parts(ctx, st, size, note, price, paused, act, look=None):
    """_send and _book: (what became of it as _send says, the lib's answer or error, what filled, of how much, is it in the
    book). Where one market order may fill less than was asked (venue_traits: close_in_parts) order after order, each in the
    book before the next leaves (manager/flatten.close_in_parts); 'stopped' = more was to go, and it is not sent."""
    import flatten
    in_parts = venue_traits.has(venue_of(ctx.venue), "close_in_parts")
    last, share, unbooked = None, st.mine, False

    def send(qty, n):
        nonlocal last, unbooked
        try:
            how, last = _send(ctx, st, qty, note, look)
        except getattr(flatten, "NotSent", ()) as e:
            if not n:
                raise
            if e.why == "started":
                _say("started", ctx.sym, ctx.side, rest=qty)
            raise _Ends("stopped", why=f"not sent: {e.why}") from e
        if how == "nothing" and n:
            return None
        if how != "closed":
            raise _Ends(how, last)
        got = _filled(qty, last)
        if ctx.generic:
            if act == "all" and _in_flight(ctx):
                _drain(ctx)   # the reconciler's fill goes into the book first: what it took is no part of this one
            if not _book(ctx, st, qty, last, price):
                unbooked = True
                if in_parts and got + max(1e-12, qty * 1e-9) < qty:
                    raise _Ends("stopped", why="what filled is not in the book")
        return got

    def left(done):
        rest = size - done
        if _started(paused):
            _say("started", ctx.sym, ctx.side, rest=rest)
            raise _Ends("stopped", why="trading was started meanwhile")
        if not ctx.order.may_close_more():
            raise _Ends("stopped", why="the time for it is up")
        try:
            if _stops_follow(ctx, st):
                fired, unknown = ctx.order.stopped_out(ctx.env, ctx.sym, ctx.side, st.since, wait=True, closing=max(0.0, st.qty - done) if st.qty else True,
                                                       **_user_close(ctx.order.stopped_out))
                if unknown and act != "all":
                    raise _Ends("stopped", why="what Blave's stops closed is not known")
                _less_fired(st, fired)
        except _Ends:
            raise
        except Exception as e:
            if act != "all":
                raise _Ends("stopped", why=f"what Blave's stops closed is not known ({type(e).__name__}: {e})") from e
            print(f"Blave's stops not read again: {type(e).__name__}: {e}")
        try:
            if act != "all" and st.kind != "whole":   # never more than is still Blave's of it
                st.row = _own_book(ctx).get(ctx.sym) or {}
                rest -= max(0.0, share - done - _still_mine(st, st.row, 0.0))
            rest = float(f"{max(0.0, rest):.12g}")
            rows = ctx.acct.get_positions(ctx.env)
            if rest:
                rows = ctx.acct.positions_for_close(ctx.env, rows, {(ctx.sym, ctx.side): rest})
            rest = min(rest, _size_on(_rows(rows, ctx.sym), ctx.side))
        except Exception as e:
            raise _Ends("stopped", why=f"the position or Blave's book was not read ({type(e).__name__}: {e})") from e
        small = rest and _too_small(ctx, rest)
        if small == "refused":
            raise _Ends("failed")
        return 0.0 if small else rest

    how, got, why = "closed", 0.0, None
    try:
        if in_parts:
            got, over = flatten.close_in_parts(size, send, left)
            size = got if over else size
        else:
            got = send(size, 0)
    except _Ends as e:
        how, last, got, why = e.how, e.r, getattr(e, "closed", 0.0), e.why
    if why:
        print(f"no more of {ctx.side} {ctx.sym} is sent: {why}")
    return how, last, got, size, ctx.generic and not unbooked


def _confirm(ctx, most):
    """Read the side until it shows no more than `most`: the last read, None = not read."""
    now = None
    for wait in CONFIRM_GAPS_S:
        time.sleep(wait)
        try:
            now = _held_now(ctx)
        except Exception as e:
            logging.warning(f"close_symbol {ctx.sym}: the position was not read after the close ({type(e).__name__}: {e})")
            now = None
            continue
        if now <= most + max(1e-9, 1e-6 * most):
            break
    return now


def _zero(ctx, st):
    """The account shows none of that side any more: neither does the book. False = it could not be done."""
    import lib.portfolio as pf
    sym, side, key = ctx.sym, ctx.side, _book_key(ctx.venue)
    if any(not _left_behind(m) for m in _drain(ctx)):   # a fill booked after this would turn the book round
        print(f"an order of Blave's on {sym} is still on its way — its book is left to the next rounds")
        return True
    was = _own_row(ctx, sym)
    if was is None:
        print(f"WARNING: Blave's book cannot be read — the next rounds compare {sym} with the account")
        return False
    if was.get("side") not in (None, side) and _own_only():
        print(f"Blave's own {was.get('side')} {sym} stays on its book: the next rounds compare it with the account")
        return True
    # by default the book of the exchange traded on, which another bound one's close is not on
    at = {"venue": key} if hasattr(pf, "book_venue") and pf.book_venue() not in (None, key) else {}
    if was.get("side") != side and (st.was or {}).get("side") == side:   # this close took it to 0: what offset the user's own is still to be told
        was = {**st.was, "qty": 0.0}
    try:
        tells = getattr(pf, "tells_netted_left", None)   # not in an older lib
        with tells({sym}, book={sym: was}, **at) if tells and was.get("side") == side else contextlib.nullcontext():
            pf.zero_ledger_symbols({sym}, **at)
    except Exception as e:   # the seed locked or broken: the close itself is logged
        print(f"WARNING: {sym} closed, but Blave's book was not zeroed ({type(e).__name__}: {e})")
        pf._record_order_error(sym, ctx.venue, f"close_symbol: the book was not zeroed: {e}")
        return False
    return True


def _started(paused):
    """Was trading paused when this began, and has the user started it since (= manager/flatten._resumed)?"""
    import flatten
    return bool(paused and paused[0]) and (not os.path.exists(flatten.guard.halt_on_file()) or flatten._started_since(*paused))


def _too_small(ctx, size):
    """Can `size` not go out as an order: 'dust' (under the venue's minimum), 'refused' (said), or None."""
    from lib.portfolio import _record_order_error
    try:
        # no price arg: with it format_qty also enforces min notional, which
        # reduce-only closes are exempt from on some venues (flatten audit S2)
        ctx.order.format_qty(ctx.env, ctx.sym, size)
    except ValueError as e:
        # only the tagged minimum is dust (= manager/flatten): a suspended / delisted
        # contract's ValueError leaves the whole position open
        if _BELOW_MIN_RE.search(str(e)):
            print(f"{ctx.sym} {ctx.side} {size} is below the venue minimum — dust left")
            return "dust"
        print(f"close not sent: {e}")
        _record_order_error(ctx.sym, ctx.venue, f"close_symbol: {e}")
        return "refused"
    return None


def _row_says_why(ctx, e):
    """The exchange took no order: the close's own row has the words (flatten.settling_row)."""
    import flatten
    return getattr(flatten, "settling_row", lambda *_: None)(ctx.venue, e) is not None


def _partial(ctx, size, got, row=True):
    """Did less than `size` fill? Said. row False: why is in the row there is."""
    from lib.portfolio import _record_order_error
    if got + max(1e-12, size * 1e-9) >= size:
        return False
    print(f"close filled {got}/{size} — {ctx.sym} 未平完; the rest is still open")
    if row:
        _record_order_error(ctx.sym, ctx.venue, f"close_symbol: {ctx.sym} 未平完(成交 {got:g} / {size:g})")
    return True


def _after(ctx, ok, unknown=False, note=None, dust=False):
    """Read and print what is left. The exit code. dust: what is left is too small to send."""
    try:
        rows, regular, algo = read_state(ctx, "after")
    except Exception as e:
        print(f"read after the close failed ({type(e).__name__}: {e}) — result unverified")
        if note and not unknown:
            print(note)
        return FAILED
    if _size_on(rows, ctx.side) and not (ok and dust):
        print(f"WARNING: {ctx.side} {ctx.sym} still open")
        if note and not unknown:  # "close it now" next to a close that may have filled = a double close
            print(note)
        ok = False
    if regular or algo:
        print(f"WARNING: {ctx.sym} still has open orders")
        ok = False
    if algo is None:
        print("WARNING: conditional orders could not be verified")
        ok = False
    return OK if ok else FAILED


@contextlib.contextmanager
def _only_close(ctx):
    """One close of a symbol at a time on this machine, whoever started it: from before the position and the book are read
    until the fill is booked. The OS drops the lock with the process. Raises Refused: another one goes on past the wait, or
    that cannot be told (no lock to be had). Then only `--share all` goes on: the user said the whole position, and it only reduces."""
    import lib.portfolio as pf
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(pf._file_lock(os.path.join("state", "locks", f"close_{_book_key(ctx.venue)}_{ctx.sym}.lock"), CLOSE_LOCK_WAIT_S))
        except (OSError, AttributeError) as e:   # AttributeError: a lib/portfolio.py from before _file_lock
            why = e.__context__ or e if isinstance(e, TimeoutError) else e   # past the wait: what the last try said
            if isinstance(e, TimeoutError) and getattr(why, "errno", None) in (None, *_LOCK_HELD):   # no reason given: taken as held
                _say("busy", ctx.sym, ctx.side)
                raise Refused(f"another close of {ctx.sym} is going on — nothing closed")
            if ctx.share != "all":
                _say("lock_unread", ctx.sym, ctx.side)
                raise Refused(f"whether another close of {ctx.sym} is going on could not be checked ({type(why).__name__}: {why}) — nothing closed")
            logging.warning(f"close_symbol {ctx.sym}: goes on without its lock ({type(why).__name__}: {why})")
        yield


def _is_held(e):
    """Is it the parked-order file that another process holds, as 全部平倉 does all the way through?"""
    import lib.portfolio as pf
    busy = getattr(getattr(pf, "_unconfirmed", None), "ParkBusy", ())
    while e is not None:
        if isinstance(e, busy):
            return True
        e = e.__cause__ or e.__context__
    return False


def run_close(ctx, dry_run=False, share=None):
    import flatten
    ctx.share = share
    check_answered(ctx, share)
    paused = flatten._pauses() if hasattr(flatten, "_pauses") else None   # before any wait: a start meanwhile is noticed
    with contextlib.nullcontext() if dry_run else _only_close(ctx):
        return _run_close(ctx, dry_run, share, paused)


def _run_close(ctx, dry_run, share, paused):
    from lib import guard
    sym, side = ctx.sym, ctx.side
    busy = wait_inflight(ctx) or ()
    rows, regular, algo = read_before_change(ctx, "before")
    check_other_side(ctx, rows)
    have = _size_on(rows, side)
    if not have:
        print(f"no {side} {sym} position — nothing sent, orders left as they are")
        if regular or algo:
            print(f"WARNING: {sym} still has {len(regular)} open and {len(algo or [])} conditional "
                  f"order(s) on this account — not cancelled: "
                  f"{', '.join(str(_oid(o)) for o in regular)} {', '.join(str(_algo_id(o)) for o in algo or [])}")
        return NO_POSITION
    st, act = judge(ctx, have, share, busy)
    if act == "ask":
        return ASK
    if dry_run:
        print("dry run — nothing sent")
        return OK
    if _started(paused):
        _say("started", sym, side, rest=st.have)
        raise Refused("trading was started meanwhile — nothing closed")
    # an explicit close goes out while trading is paused — without the pass the
    # cancels below would pass HALT and the close after them would not
    guard.grant_halt_closes("close_symbol")
    price = next((_number(p.get("mark_price")) for p in rows if p.get("side") == side), None) or 0.0
    try:
        if act == "all":
            return _close_all(ctx, st, regular, algo, price, paused)
        return _close_own(ctx, st, act, share, regular, price, paused)
    finally:
        _stops_back(ctx, st)


def _close_all(ctx, st, regular, algo, price, paused):
    """The user said all of it: the symbol's orders come off, then the whole side. From the first cancel on it goes through,
    whatever else is on its way beside it: it only reduces, and nothing protects the position any more."""
    from lib.portfolio import _record_order_error
    sym, side, env, order = ctx.sym, ctx.side, ctx.env, ctx.order
    unprotected = (f"WARNING: protective orders on {sym} were cancelled but the {side} position may "
                   f"still be OPEN and UNPROTECTED — check and close it on the exchange now")
    ok = True
    if algo is None:
        print("WARNING: conditional orders cannot be listed on this venue lib — they may survive")
        ok = False
    try:
        if _stops_follow(ctx, st):   # cancel_all_orders would drop the record they are put back by, should this not close
            ok = _cancel_regular(ctx, regular)[1] and ok
            fired, _ = order.stopped_out(env, sym, side, st.since, wait=True, closing=st.qty or True, **_user_close(order.stopped_out))
            _less_fired(st, fired)
        elif not _cancel(order, env, sym, regular, algo):
            print("WARNING: this venue lib cannot cancel conditional orders")
            ok = False
    except Exception as e:
        print(f"cancel failed: {type(e).__name__}: {e}")
        _record_order_error(sym, ctx.venue, f"close_symbol cancel: {e}")
        ok = False

    # sized from a fresh read: a TP/SL may have fired between the snapshot and the
    # cancel; if that read fails, close the pre-cancel size (reduce-only caps it)
    size = st.have
    try:
        size = _held_now(ctx)
    except Exception as e:
        print(f"position re-read after cancel failed ({type(e).__name__}: {e}) — closing the pre-cancel size reduce-only")
        ok = False
    if not size:
        print(f"{side} {sym} is already gone after the cancel (a trigger fired?) — no close sent")
        return _after(ctx, ok, note=unprotected)
    small = _too_small(ctx, size)
    if small:
        return _after(ctx, ok and small == "dust", note=unprotected, dust=small == "dust")
    how, r, got, size, booked = _close_parts(ctx, st, size, unprotected, price, paused, "all")
    if how != "closed":
        if got:
            _partial(ctx, size, got, not _row_says_why(ctx, r))
        return _after(ctx, False, how == "unknown", unprotected)
    ok = ok and (booked or not ctx.generic)
    if _partial(ctx, size, got):
        return _after(ctx, False, note=unprotected)
    if _confirm(ctx, 0.0) != 0:
        return _after(ctx, False, note=unprotected)
    if ctx.generic and booked:   # a fill still to be booked would turn a zeroed book round
        ok = _zero(ctx, st) and ok
    _say("closed", sym, side, got=got)
    return _after(ctx, ok)


def _close_own(ctx, st, act, share, regular, price, paused):
    """Never more than Blave's. 'direct', the position is all Blave's: the open orders that may hold its size come off, the
    stops only once the account shows none of it left. 'blave': the user's orders stay, and Blave's stops come off once its
    part is closed."""
    import flatten
    sym, side, env, order = ctx.sym, ctx.side, ctx.env, ctx.order
    cancelled, tried, ok = False, False, True

    def stop(what, why, **n):
        """Not sent: nothing was changed (Refused), or the open orders are off already (FAILED)."""
        old = what == "position_old"
        _say("position_old_cancelled" if old and cancelled else what, sym, side, **n)
        if not cancelled:
            raise Refused(f"{why} — nothing closed")
        if not old:
            _say("cancelled", sym, side)
        print(f"{why} — not closed; the stops were left as they are")
        return FAILED

    def look():
        if _started(paused):
            raise flatten.NotSent("started")
        if _in_flight(ctx):
            raise flatten.NotSent("busy")
        try:
            row = _own_book(ctx).get(sym) or {}
        except Exception as e:
            raise flatten.NotSent("record") from e
        if any(row.get(k) != st.row.get(k) for k in ("side", "qty", "size")):
            raise flatten.NotSent("changed")

    for _ in range(3):
        if act == "direct" and not tried:
            tried, (cancelled, went) = True, _cancel_regular(ctx, regular)
            ok = ok and went
        try:
            now = _held_now(ctx)
        except Exception as e:
            return stop("position_old", f"the position was not read again ({type(e).__name__}: {e})")
        if not now:
            print(f"{side} {sym} is already gone — no close sent")
            return _after(ctx, ok)
        if st.kind == "whole":
            st.have = st.mine = now
        same = abs(now - st.have) <= max(1e-9, 1e-6 * now)
        if same and _stops_follow(ctx, st):
            try:
                fired, unknown = order.stopped_out(env, sym, side, st.since, wait=True, closing=st.qty or True, **_user_close(order.stopped_out))
            except Exception as e:   # they are on again (stopped_out)
                return stop("record_unread", f"what Blave's stops closed is not known ({type(e).__name__}: {e})")
            same = st.fired is None or not unknown and abs(fired - st.fired) <= 1e-12   # None: the account is the bot's whole
        if same:
            size = now if act == "direct" else min(now, st.mine)
            small = _too_small(ctx, size)
            if small:   # Blave's part alone is never made larger
                return _after(ctx, ok and small == "dust", dust=small == "dust") if act == "direct" else FAILED
            try:
                how, r, got, size, booked = _close_parts(ctx, st, size, f"the {side} {sym} position is still open, its stops as they were",
                                                         price, paused, act, look if hasattr(flatten, "NotSent") else None)
                break
            except getattr(flatten, "NotSent", ()) as e:
                if e.why == "busy" or _is_held(e):
                    return stop("busy", f"an order of Blave's on {sym} is on its way")
                if e.why == "started":
                    return stop("started", "trading was started meanwhile", rest=size)
                if e.why == "record":
                    return stop("record_unread", "Blave's record of the order could not be written or read")
        # it is not what it was judged by: judged again
        _stops_back(ctx, st)
        try:
            st, act = judge(ctx, now, share, cancelled=cancelled)
        except Refused as e:
            if not cancelled:
                raise
            print(f"not closed: {e}")
            return FAILED
        if act == "ask":
            return ASK
    else:
        return stop("position_old", "the position kept changing")

    if how != "closed":
        if getattr(r, "occupied", None) is True:   # by the lib alone: a refusal, or nothing sent, may have another cause
            if got:
                _say("held_by_orders", sym, side, mine=size, got=got)
            else:
                _say("held_by_orders_none", sym, side, mine=size)
        if got:
            _partial(ctx, size, got, not _row_says_why(ctx, r))
        return _after(ctx, False, how == "unknown")
    ok = ok and (booked or not ctx.generic)
    if _partial(ctx, size, got):
        closing = "sell" if side == "long" else "buy"
        if got and act == "blave" and any(not _is_stop(ctx, o) and (o.get("reduce_only") or str(o.get("side") or "").lower() == closing) for o in regular):
            _say("held_by_orders", sym, side, mine=size, got=got)
        return _after(ctx, False)
    rest = _confirm(ctx, now - size)
    if rest == 0:
        ok = (not booked or _zero(ctx, st)) and ok
        _say("closed", sym, side, got=got)
    if act == "direct":
        if rest != 0:
            return _after(ctx, False)
        try:
            _, regular, algo = read_state(ctx, "closed")
            if (regular or algo) and not _cancel(order, env, sym, regular, algo):
                print("WARNING: this venue lib cannot cancel conditional orders")
                ok = False
        except Exception as e:
            print(f"cancelling what is left on {sym} failed: {type(e).__name__}: {e}")
            ok = False
        return _after(ctx, ok)
    if rest is None or rest > now - size + max(1e-9, 1e-6 * now):
        print(f"the close is not seen on the account yet — Blave's stops on {sym} stay as they are")
        return FAILED
    ok = _cancel_own_stops(ctx) and ok
    if rest:
        _say("mine_closed", sym, side, got=got, rest=rest)
    try:
        _, regular, algo = read_state(ctx, "after")
        left = len(regular) + len({_algo_id(o) for o in algo or []})
        if left:
            _say("orders_left", sym, side, n=left)
        if algo is None:
            print("stops cannot be listed apart on this venue lib — tell the user to check them on the exchange")
    except Exception as e:
        print(f"read after the close failed ({type(e).__name__}: {e}) — what orders are left is not known")
        ok = False
    return OK if ok else FAILED


def refuse_form_answer(guard):
    """stop_strategy.stop and close_symbol start here: raises Refused in a turn that answers a form."""
    check = getattr(guard, "form_answer_refusal", None)   # half-updated workspace: an older lib/guard.py has no check
    why = check() if check else None
    if why:
        raise Refused(why)


def close_symbol(venue, symbol, side, key_name=None, secret_name=None, passphrase_name=None,
                 demo_name=None, dry_run=False, share=None):
    """Run from the workspace root. Returns an exit code; raises Refused."""
    from lib import guard
    refuse_form_answer(guard)
    try:   # before anything is read: another agent turn's close on this machine finishes first (lib/guard)
        guard.hold_turn_money()
    except guard.TurnMoneyBusy as e:
        raise Refused(str(e))
    ctx = prepare(venue, symbol, side, key_name, secret_name, passphrase_name, demo_name)
    try:
        return run_close(ctx, dry_run, share)
    finally:
        if not dry_run:   # what this close took off a position still open: told now when paused (no round follows)
            try:
                from lib import venue_wiring
                getattr(venue_wiring, "tell_missing_stops", lambda **_: None)(close_done=True)
            except Exception as e:
                logging.warning(f"close_symbol: gone stops not checked ({type(e).__name__}: {e})")


def add_key_args(ap):
    ap.add_argument("--key-name", help=".env name of the API key")
    ap.add_argument("--secret-name", help=".env name of the secret")
    ap.add_argument("--passphrase-name", help=".env name of the passphrase (OKX)")
    ap.add_argument("--demo-name", help=".env name of the demo flag; omitted = live")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Close one perp position on one venue.")
    ap.add_argument("--venue", required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--side", required=True, choices=("long", "short"))
    add_key_args(ap)
    ap.add_argument("--share", choices=("blave", "all"), help="what the user said to close: Blave's part, or all of it")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--account", help="exchange account id on a machine with several (its keys, its book)")
    a = ap.parse_args(argv)
    if a.account and os.environ.get("BLAVE_ACCOUNT") != a.account:
        print("REFUSED: --account is read when the script starts (python3 manager/close_symbol.py --account …)")
        return REFUSED
    os.chdir(ROOT)
    from lib import guard
    if hasattr(guard, "books_own_fills"):   # an older lib/guard has no such record
        guard.books_own_fills()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        return close_symbol(a.venue, a.symbol, a.side, a.key_name, a.secret_name,
                            a.passphrase_name, a.demo_name, a.dry_run, a.share)
    except Refused as e:
        print(f"REFUSED: {e}")
        return REFUSED


if __name__ == "__main__":
    # the user's close: 群益 logs in now, not after the reconciler's re-login backoff (lib/order_capital)
    os.environ["BLAVE_CAPITAL_OWN_BACKOFF"] = "1"
    sys.exit(main())
