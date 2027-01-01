"""
Portfolio reporter: ships the machine's portfolio state to the Blave backend
(POST /openclaw/agent/portfolio) so the workspace's 投資組合 view can render
without a VM round-trip — the same report/read split strategy_reporter.py uses.

What it collects, and why each piece has to come from here:
  - manager/portfolio_config.json  weights / leverage / capital / exchange routing
  - strategies/<n>/state.json      each strategy's live signal + when it last moved
  - crontab + state/deployments.json
                                   whether a strategy is actually SCHEDULED; a
                                   weighted strategy with no schedule trades on
                                   a frozen signal and nothing else notices.
                                   Two sources because Type A/C strategies get
                                   NO crontab/schtasks entry at all — see
                                   scheduled_strategies()
  - manager/last_reconcile.json    the only record of real exchange positions
                                   (written by lib/portfolio.reconcile)
  - manager/orders.jsonl           what was actually sent to the exchange
  - manager/account.json           live equity/positions per venue, written by
                                   account_reader.py — read as JSON, never
                                   executed; a broken account module shows up
                                   as that file's "error" field, not as this
                                   report dying
  - state/heartbeat/reconciler     is the auto-trader alive
  - state/events.jsonl             機器側 P1／P2 事件(events.py):平台落
                                   agent_event 再依級別 fan-out,回應的
                                   acked_through 是這個檔的水位線
  - 磁碟／記憶體／gateway、配對的 chat id
                                   平台每小時 SSH 進機器巡檢的那支掃描退役後,
                                   這幾件事只剩這條路上來(resources /
                                   tg_chat_ids)

VM auth = proxy-{ttyd_password} (BLAVE_PROXY_TOKEN), same trust model as the
chat transport and strategy_reporter: the token resolves to this user only.
"""
import ast
import ctypes
import hashlib
import hmac
import json
import math
import os
import platform
import re
import secrets
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import atomic_file
import events
import exec_style
import fubon_service
import hyperliquid_connect
import kline_cache_heal
import save_routing
import sdk_sync
import sinopac_service
import team_host
import venue_traits

BASE = os.environ.get("BLAVE_AGENT_BASE") or (
    r"C:\blave-agent" if os.name == "nt" else "/opt/blave-agent"
)
WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
# The workspace has its own state/ — NOT the runtime's /opt/blave-agent/state.
# reconciler.py touches `state/heartbeat/reconciler` and lib/guard.py writes
# `state/HALT`, both relative to the workspace they run in. Reading the runtime
# dir instead silently reports every machine as "reconciler dead".
WORKSPACE_STATE = os.path.join(WORKSPACE, "state")
API_URL = os.environ.get(
    "BLAVE_PORTFOLIO_URL", "https://api.blave.org/openclaw/agent/portfolio"
)
PROXY_TOKEN = os.environ.get("BLAVE_PROXY_TOKEN", "")

ORDERS_TAIL = 20  # 最近下單只給一屏的量,orders.jsonl 會一直長
from reconciler_presence import HEARTBEAT_STALE_S, last_sign_of_life  # noqa: E402  one threshold for both (stdlib-only module)


def _read_json(path, default=None):
    """utf-8 explicitly, never the locale default: strategy names reach these
    files from STRATEGY_NAME (may contain spaces/dots/Chinese), and on a cp950
    Windows box a locale-default read raises UnicodeDecodeError — which lands
    in the `except` below (UnicodeDecodeError is a ValueError) as a silent
    `default` — "nothing there" rather than "could not read". No
    errors="replace" (unlike _strategy_market's open() below): mojibake in a
    JSON key is worse than a clean parse failure."""
    try:
        return atomic_file.load_json(path, encoding="utf-8")
    except (OSError, ValueError):
        return default


def _read_lines(path):
    with open(path) as f:
        return f.readlines()


def _mtime(path):
    try:
        return int(os.path.getmtime(path))
    except OSError:
        return None


# Read once at import: a long-lived bridge that sends this report must say which
# code it is running, not what the updater has since put on disk. The updater
# restarts both bridges on every swap (control/updater.py restart_bridges, a failed
# restart rolls the swap back), so the two only differ for the seconds in between.
RUNTIME_VERSION = atomic_file.read_version(os.path.join(os.path.dirname(os.path.abspath(__file__)), "VERSION"))

# The runtime half of the accounts handshake (spec multi-account-per-host v3 §4.2, §13): the web bridge
# writes it at start, naming this runtime's version; manager/start_reconciler.sh runs one reconciler per
# account only while it names the runtime in <base>/current. The Linux cloud, and the desktop whose daemon
# runs one reconciler per account with its handshake holding (local_daemon writes it, spec
# desktop-multi-account §4.3); a Windows cloud machine keeps one reconciler (§4.2 M9).
RUNTIME_CAPS_PATH = os.path.join(WORKSPACE_STATE, "runtime_caps.json")


def _accounts_platform():
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        # the daemon's own answer (local_daemon.AccountSupervisors.takes_accounts), read through the host it
        # registered — this module never imports command_listener
        import reconciler_presence
        takes = getattr(reconciler_presence.LOCAL_HOST, "takes_accounts", None)
        return bool(callable(takes) and takes())
    return sys.platform.startswith("linux")


def write_runtime_caps(accounts):
    """`accounts` = the command layer's accounts level (0 = it takes no account command): written
    only on a Linux cloud machine whose command layer takes them; True when written."""
    if not accounts or not _accounts_platform() or not RUNTIME_VERSION:
        return False
    os.makedirs(WORKSPACE_STATE, exist_ok=True)
    with atomic_file.replacing(RUNTIME_CAPS_PATH, encoding="utf-8") as f:
        json.dump({"accounts": int(accounts), "runtime": RUNTIME_VERSION}, f)
    return True


def _ws_lib_accounts_version():
    try:
        m = re.search(rb"^ACCOUNTS_VERSION = ([0-9]+)", atomic_file.read_bytes(os.path.join(WORKSPACE, "lib", "accounts.py")),
                      re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 0


def runtime_caps():
    """{"accounts": n} when this runtime wrote the handshake and the workspace lib declares accounts —
    the pages offer adding an account only then; None otherwise."""
    caps = _read_json(RUNTIME_CAPS_PATH)
    n = caps.get("accounts") if isinstance(caps, dict) else None
    lib = _ws_lib_accounts_version()
    if (not isinstance(n, int) or isinstance(n, bool) or n < 1 or not RUNTIME_VERSION
            or caps.get("runtime") != RUNTIME_VERSION or not _accounts_platform() or lib < 1):
        return None
    return {"accounts": min(n, lib), "start_one": 1}   # start_one: resume / resume_wait take `alone`


# Type A/C strategies picked in 下單設定 have NO crontab line and NO scheduled
# task — command_listener's in-process scheduler runs them and records them
# here instead (its _sync_deployment_registry / _prune_deployment_registry run
# on every 60s cycle, so this file tracks the currently-picked set live rather
# than being a one-shot registration). Type B entries are typed "cron" and the
# reconciler's is "daemon"; only this type is ours to read.
_AC_DEPLOY_TYPE = "wait_for_bar"


def _in_process_scheduled():
    """Type A/C names the in-process scheduler owns. Empty set (not None) when
    the file is missing — a machine with no Type A/C strategy legitimately has
    none, and the OS schedule scan below is what decides "unknown"."""
    deps = _read_json(os.path.join(WORKSPACE_STATE, "deployments.json"), {})
    if not isinstance(deps, dict):
        return set()
    return {n for n, e in deps.items()
            if isinstance(e, dict) and e.get("type") == _AC_DEPLOY_TYPE}


def scheduled_strategies():
    """Names with a live schedule — the OS scheduler (crontab on Linux,
    schtasks on Windows) UNION the in-process scheduler's registry.

    A weighted strategy with no schedule is the quiet failure this whole view
    exists to surface: state.json never updates, so the reconciler keeps sizing
    a real position from a signal that stopped moving days ago. Returns None
    (not an empty set) when the OS schedule can't be read, so the UI can say
    "unknown" instead of accusing every strategy of being unscheduled — the
    in-process registry can't stand in for that, since it says nothing about
    Type B.

    For Type A/C this reports registration, not a successful tick: "funded"
    implies "registered" because there is no external schedule left to be
    missing. The failure that registration can't see (scheduler thread wedged,
    every tick erroring) is caught by the caller's own state.json freshness and
    by manager/healthcheck.py's heartbeat check, both unchanged.
    """
    in_process = _in_process_scheduled()
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        # local (desktop) mode schedules Type A/C in-process only and never
        # reads the user's own crontab — see command_listener._local_mode
        return in_process
    if platform.system() == "Windows":
        # deployment.md's task-name convention: blaveclaw-strategy-<name>
        try:
            out = subprocess.run(
                ["schtasks", "/query", "/fo", "csv", "/nh"], stdin=subprocess.DEVNULL,
                # errors="replace" like every schtasks/crontab call in
                # command_listener.py: text=True decodes with the locale
                # encoding and STRICT errors, and a UnicodeDecodeError is
                # neither OSError nor SubprocessError — it would escape the
                # except below and kill the whole report over one task name
                # the codepage can't represent. Degrade to a mangled name
                # (that one strategy drops out of the set) instead.
                capture_output=True, text=True, errors="replace", timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        # both task families count as "scheduled": agent-made
        # blaveclaw-strategy-* and the web picker's blave-web-strategy-*
        # (command_listener's schtasks twin of the tagged cron lines)
        return set(re.findall(r"blaveclaw-strategy-([^\",]+)", out.stdout)) | \
            set(re.findall(r"blave-web-strategy-([^\",]+)", out.stdout)) | \
            in_process
    try:
        out = subprocess.run(
            ["crontab", "-l"],  # errors="replace": see the schtasks call above
            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        if "no crontab" in (out.stderr or "").lower():
            return in_process
        return None
    # Both agent-written forms count (references/deployment.md): run_strategy.sh
    # for Type B, wait_for_bar.py for a Type A/C the agent scheduled by hand.
    # Same pair command_listener._purge_strategy_schedules already matches on.
    return set(re.findall(r"run_strategy\.sh\s+(\S+)", out.stdout)) | \
        set(re.findall(r"wait_for_bar\.py\s+(\S+)", out.stdout)) | \
        in_process


_OWN_CRON_RES = (re.compile(r"""run_strategy\.sh["']?\s+["']?([^\s"'/\\;&|]+)(?=["'\s;&|]|$)"""),
                 re.compile(r"""strategies[/\\]([^\s"'/\\;&|]+)[/\\]strategy\.py"""))   # = command_listener._strategy_cron_res


def own_schedule():
    """Names on a schedule line of their own (Type B: they run, and may order, without 啟動下單 and without the
    reconciler), sorted; None = the schedule did not read. = the schedule half of
    command_listener._self_ordering_strategies; `scheduled` above mixes them with Type A/C. Cloud only."""
    win = platform.system() == "Windows"
    try:
        out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"] if win else ["crontab", "-l"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, errors="replace", timeout=30 if win else 10)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return [] if not win and "no crontab" in (out.stderr or "").lower() else None
    if win:
        return sorted(set(re.findall(r"(?:blaveclaw|blave-web)-strategy-([^\",]+)", out.stdout)))
    lines = [l for l in out.stdout.splitlines() if not l.lstrip().startswith("#")]
    return sorted({n for l in lines for r in _OWN_CRON_RES for n in r.findall(l)})


_MARKET_RE = re.compile(r'^\s*MARKET\s*=\s*["\']([a-z]+)["\']', re.M)


def _strategy_market(name):
    """strategy.py 的 MARKET 常數(swap|spot)。沒宣告=swap——與現況一致
    (全機隊實測過的下單路徑只有 USDT 本位合約),UI 要靠它標示錢包。"""
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            m = _MARKET_RE.search(f.read())
        return m.group(1) if m else "swap"
    except OSError:
        return "swap"


# a portfolio (Type C) state's weights, as forwarded: the report is cached by the
# api and has hit 413 before — never an unbounded map
PORTFOLIO_WEIGHTS_MAX = 100
_WEIGHT_SYM_RE = re.compile(r"^[A-Z0-9]{1,30}$")


def _portfolio_weights(raw):
    """{SYMBOL: finite float} from a Type C state's `weights` (lib/runner.
    typec_live_state), or None when there are none. Keys canonical (dashless
    upper), non-finite / non-numeric values and malformed keys dropped; zero
    weights dropped (they target nothing); at most PORTFOLIO_WEIGHTS_MAX
    symbols, the largest |weight| first so a truncated map keeps what trades
    most. The machine's own targets always use the full file — this is display."""
    if not isinstance(raw, dict):
        return None
    out = {}
    for k, v in raw.items():
        sym = str(k).replace("-", "").upper()
        if not _WEIGHT_SYM_RE.match(sym) or isinstance(v, bool):
            continue
        try:
            w = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(w) or w == 0:
            continue
        out[sym] = round(w, 8)
    top = sorted(out.items(), key=lambda kv: -abs(kv[1]))[:PORTFOLIO_WEIGHTS_MAX]
    return dict(top)


def _portfolio_universe(raw):
    """Every member of a Type C state's `weights`, zero weights included, in the
    state's order (canonical, validated as _portfolio_weights, at most
    PORTFOLIO_WEIGHTS_MAX). `weights` drops zeros, so a portfolio that is flat
    right now would otherwise report no members at all and the amounts table
    could neither name what it trades nor tell its currency."""
    if not isinstance(raw, dict):
        return []
    out = []
    for k, v in raw.items():
        sym = str(k).replace("-", "").upper()
        if not _WEIGHT_SYM_RE.match(sym) or isinstance(v, bool) or sym in out:
            continue
        try:
            float(v)
        except (TypeError, ValueError):
            continue
        out.append(sym)
        if len(out) >= PORTFOLIO_WEIGHTS_MAX:
            break
    return out


def strategy_states():
    """{name: {symbol, position, market, updated_at}} from strategies/*/state.json;
    a portfolio (Type C) state also carries `type`, `weights`, `universe` and
    `rebalance_at`."""
    root = os.path.join(WORKSPACE, "strategies")
    states = {}
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return states
    for name in entries:
        path = os.path.join(root, name, "state.json")
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        states[name] = {
            "symbol": data.get("symbol"),
            "position": data.get("position", 0),
            "market": _strategy_market(name),
            "updated_at": _mtime(path),
        }
        weights = _portfolio_weights(data.get("weights"))
        if weights is not None:
            states[name]["type"] = "portfolio"
            states[name]["weights"] = weights
            states[name]["universe"] = _portfolio_universe(data.get("weights"))
            try:
                ra = int(data.get("rebalance_at"))
                states[name]["rebalance_at"] = ra if ra > 0 else None
            except (TypeError, ValueError):
                states[name]["rebalance_at"] = None
        states[name].update(_tw_closes(data))
    return states


# Taiwan stock / ETF code, = shell trade.js TR_TWSTOCK_RE and lib/paper_data._TW_STOCK_RE
_TW_STOCK_RE = re.compile(r"^\d{4,6}[A-Z]?(?:\.TWO?)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TW_LOT = 1000


def _fin(v):
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _tw_closes(data):
    """A state's Taiwan-stock sizing closes (lib/runner.tw_carry_closes / tw_fetch_closes), validated:
    {raw_closes: {SYM: px}, raw_close_dates: {SYM: date}, raw_closes_est: [SYM]} or {} — only symbols with
    both a finite positive close and a date, at most PORTFOLIO_WEIGHTS_MAX."""
    px, dt = data.get("raw_closes"), data.get("raw_close_dates")
    if not isinstance(px, dict) or not isinstance(dt, dict):
        return {}
    est = data.get("raw_closes_est") if isinstance(data.get("raw_closes_est"), list) else []
    closes, dates = {}, {}
    for k, v in px.items():
        sym = str(k).upper()
        d = dt.get(k)
        if not _TW_STOCK_RE.match(sym) or not isinstance(d, str) or not _DATE_RE.match(d):
            continue
        x = _fin(v)
        if x is None or x <= 0:
            continue
        closes[sym], dates[sym] = x, d
        if len(closes) >= PORTFOLIO_WEIGHTS_MAX:
            break
    if not closes:
        return {}
    out = {"raw_closes": closes, "raw_close_dates": dates}
    marked = sorted({str(k).upper() for k in est if isinstance(k, str)} & set(closes))
    if marked:
        out["raw_closes_est"] = marked
    return out


def tw_trading_day():
    """Today's (Taipei) TWSE trading-day verdict the workspace lib already looked up
    (state/paper_tw_day.json, lib/paper_data.tw_session_open): {date, trading} or None when
    there is none for today (no lookup yet, the holiday table unreadable). The desktop's
    session clock has no holiday table of its own; this lets it say "closed" on a holiday."""
    rec = _read_json(os.path.join(WORKSPACE_STATE, "paper_tw_day.json"))
    today = datetime.now(_TAIPEI).strftime("%Y-%m-%d")
    if not isinstance(rec, dict) or rec.get("date") != today or not isinstance(rec.get("verdict"), bool):
        return None
    return {"date": today, "trading": rec["verdict"]}


# 台指期 book keys (群益 and 統一 alike: manager/flatten._book_key maps 群益's month codes to these)
_TW_FUT_ROOTS = ("TXF", "MXF", "TMF")


def deferred_close(state_dir=None):
    """Keys a 0.1.53 close-all deferred to the session open (state/paper_tw_close.json; a 0.1.54
    lib drops them at its first round) — paper TW stocks and 台指期 roots — sorted; [] when none.
    啟動下單 (resume or resume_wait) cancels them, so the start box lists them first. `state_dir` = one
    account's state folder (trade_accounts); default the original account's."""
    rec = _read_json(os.path.join(state_dir or WORKSPACE_STATE, "paper_tw_close.json"))
    keys = rec.get("keys") if isinstance(rec, dict) else None
    if not isinstance(keys, list):
        return []
    out = set()
    for k in keys:
        if not isinstance(k, str):
            continue
        sym, spot = (k[:-5], "@spot") if k.endswith("@spot") else (k, "")
        if _TW_STOCK_RE.match(sym.upper()) or (not spot and sym.upper() in _TW_FUT_ROOTS):
            out.add(sym.upper() + spot)
    return sorted(out)[:PORTFOLIO_WEIGHTS_MAX]


def _bound_venue_ids(vens):
    """Venues that can trade: paired key, order and account libs present — field for field the
    desktop's trVenueIds (trade.js), so both sides agree on when "" means "unrouted"."""
    return sorted(k for k, v in (vens or {}).items() if isinstance(v, dict) and v.get("credentials")
                  and v.get("pair") and v.get("order") and v.get("account"))


def tw_lots(cfg, states, vens=None):
    """{row key: {lots, odd_shares, shares, unit, twd, price, price_date, est}} for every Taiwan-stock row of
    the portfolio page's 「各商品的總訊號部位」 — the contract the desktop (trade.js trTwLots) and
    the web table both follow. Row key = the table's: SYM, plus "@spot" for a spot strategy.
    A strategy whose config.exchanges entry is "paper" holds TW stocks as cash shares whatever
    its MARKET says (lib/portfolio._paper_tw_market): its legs key as SYM@spot and its own
    negative weight / position counts as 0, before summing.
      twd    = Σ amount × weight (Type C, a spot leg's negative weight as 0) or
               amount × position (Type A); a spot row below 0 is 0 (lib/portfolio)
      shares = sign × floor(|Σ amount × weight / that strategy's own close|) (raw_closes[SYM],
               the close of the round its target last changed — never re-priced while it holds)
      lots   = sign × floor(|shares| / 1000): the whole-lot part; under one lot is 0
      odd_shares = sign × (|shares| − |lots| × 1000): the odd-lot remainder (0–999). With no
               exchange bound the user places it by hand: a whole-lot order + an odd-lot order
               ("2 張 340 股"), so the page shows both
      unit   = "shares" when every contributor trades on paper (the paper account fills whole
               shares, lib/order_paper._tw_signed), else "lots" (a broker fills whole lots)
      price  = |twd| / |shares| (one strategy: its close), price_date the newest raw_close_dates,
               est = any contributor's close is in raw_closes_est (priced at a later close)
    A strategy whose config.exchanges entry is "" (unrouted) is not a contributor — only while a
    venue is bound (vens, _bound_venue_ids; None = treat as bound). With nothing bound every route
    is "" (runtime has no venue to inherit) and the page shows signal positions: "" counts then,
    as a broker row (lots). Same rule as the desktop's trRouteBlank.
    A row any funded contributor has no close for is left out: the page shows TWD as before."""
    amounts = cfg.get("amounts") if isinstance(cfg, dict) else None
    if not isinstance(amounts, dict):
        return {}
    exchanges = cfg.get("exchanges") if isinstance(cfg.get("exchanges"), dict) else {}
    bound = vens is None or bool(_bound_venue_ids(vens))
    acc, broken = {}, set()
    for name, amt in amounts.items():
        st = states.get(name) if isinstance(name, str) else None
        a = _fin(amt)
        if not isinstance(st, dict) or not a:
            continue
        if bound and name in exchanges and not exchanges[name]:
            # routing blanked (venue unbound, not saved since): the reconciler trades nothing
            # for it (lib/portfolio.aggregate_portfolio skips a strategy with no exchange)
            continue
        paper = exchanges.get(name) == "paper"
        if isinstance(st.get("weights"), dict):
            legs = {str(k).replace("-", "").upper(): _fin(w) for k, w in st["weights"].items()}
        elif st.get("symbol"):
            legs = {str(st["symbol"]).replace("-", "").upper(): _fin(st.get("position", 0))}
        else:
            continue
        closes = st.get("raw_closes") or {}
        dates = st.get("raw_close_dates") or {}
        est = set(st.get("raw_closes_est") or [])
        for sym, w in legs.items():
            if not _TW_STOCK_RE.match(sym) or not w:
                continue
            spot = st.get("market") == "spot" or paper
            if spot and w < 0 and (paper or isinstance(st.get("weights"), dict)):
                w = 0.0
            if not w:
                continue
            key = sym + ("@spot" if spot else "")
            row = acc.setdefault(key, {"twd": 0.0, "shares": 0.0, "date": None, "est": False,
                                       "paper": True})
            row["paper"] = row["paper"] and paper
            row["twd"] += a * w
            px = closes.get(sym)
            if not px:
                broken.add(key)
                continue
            row["shares"] += a * w / px
            row["date"] = max(row["date"] or "", dates.get(sym) or "") or None
            row["est"] = row["est"] or sym in est
    out = {}
    for key, row in acc.items():
        if key in broken:
            continue
        twd, shares = row["twd"], row["shares"]
        if key.endswith("@spot") and twd < 0:
            twd = shares = 0.0
        sign = 1 if shares >= 0 else -1
        whole = int(math.floor(abs(shares) + 1e-9))
        lots = int(math.floor(abs(shares) / TW_LOT + 1e-9)) * sign
        out[key] = {"lots": lots, "odd_shares": (whole - abs(lots) * TW_LOT) * sign, "shares": whole * sign,
                    "unit": "shares" if row["paper"] else "lots", "twd": round(twd, 2),
                    "price": round(abs(twd) / abs(shares), 4) if shares else None,
                    "price_date": row["date"], "est": row["est"]}
    return out


def _same_code(src_bytes, stored):
    """= workspace lib/strategy.hash_matches (the runtime cannot import the workspace lib): the
    DISPLAY_NAME line does not count, and a stamp from an older lib is the raw hash."""
    import strategy_reporter as sr
    return sr.hash_matches(src_bytes, stored)


def _price_markets(src_bytes):
    """The markets of the lib.data price fetchers the strategy uses (strategy_reporter's table;
    Taiwan futures as its internal "tw_futures")."""
    import strategy_reporter as sr
    fetchers, _ = sr._referenced_fetchers(src_bytes.decode("utf-8", errors="replace"))
    return {sr._PRICE_FETCHERS[n] for n in fetchers}


_TAIPEI_MARKETS = {"tw_stock", "tw_futures", "tw_stock_futures"}
_TAIPEI = timezone(timedelta(hours=8))


def _bar_date(bar_at, markets):
    """The trading date of a bar label (epoch seconds), "YYYY-MM-DD". Taiwan bars are labelled
    at Taipei midnight by some fetchers (fetch_twstock_ohlcv: 16:00 UTC the day before) and at
    UTC midnight of the trading date by others (the batch daily prices): read in UTC+8 both are
    that date. Everything else in UTC."""
    tz = _TAIPEI if markets and markets <= _TAIPEI_MARKETS else timezone.utc
    return datetime.fromtimestamp(bar_at, tz).strftime("%Y-%m-%d")


def _expected_closed_bar_open(td, now):
    """= workspace lib/bar_ready.expected_closed_bar_open (the runtime cannot import the
    workspace lib): open label, naive UTC, of the newest closed epoch-aligned bar."""
    epoch = datetime(1970, 1, 1)
    return epoch + ((now - epoch) // td) * td - td


# Taiwan sessions end 13:30 (stocks) / 13:45 (futures day session), Taipei time
_TW_DAY_CLOSE_MIN = 13 * 60 + 45


def _tw_latest_closed_date(now):
    """The newest Taiwan trading date whose daily bar has closed at `now` (naive UTC): today in
    Taipei once past the close on a weekday, else the weekday before. The holiday table is not
    known here: on a holiday this names the holiday, older than any bar, so no preview — a miss
    on the safe side."""
    t = now + timedelta(hours=8)
    day = t.date() if t.weekday() <= 4 and t.hour * 60 + t.minute >= _TW_DAY_CLOSE_MIN \
        else t.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day.strftime("%Y-%m-%d")


# = workspace manager/wait_for_bar._US_FINAL_HOUR: a US daily bar is final at 17:00 New York
_US_FINAL_HOUR = 17


def _us_latest_closed_date(now):
    """= workspace wait_for_bar._us_expected without its NYSE holiday table (lib.data, not
    importable here): the newest New York weekday whose daily bar is final at `now` (naive UTC).
    On a holiday this names the holiday, newer than any bar, so `latest` is false — a miss on the
    safe side, as _tw_latest_closed_date. None when the zone is unknown (no tzdata)."""
    try:
        from zoneinfo import ZoneInfo
        ny = now.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York"))
    except Exception:
        return None
    day = ny.date() if ny.hour >= _US_FINAL_HOUR else ny.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day.strftime("%Y-%m-%d")


def _preview_is_latest(bar_at, markets, td, now):
    """Is the preview's bar the newest closed one at `now` (naive UTC)? Taiwan daily: its trading
    date (_bar_date) is _tw_latest_closed_date — a backtest run during the session or before
    today's close stays a day behind; Taiwan intraday: never (labels not told apart here).
    US daily (fetch_usstock_price only, labelled at UTC midnight of the New York date): that date
    is _us_latest_closed_date. Everything else: its label is the bar wait_for_bar expects now
    (_expected_closed_bar_open)."""
    if markets and markets <= _TAIPEI_MARKETS:
        return td == timedelta(days=1) and _bar_date(bar_at, markets) == _tw_latest_closed_date(now)
    if markets == {"us_stock"}:
        return td == timedelta(days=1) and _bar_date(bar_at, markets) == _us_latest_closed_date(now)
    return datetime(1970, 1, 1) + timedelta(seconds=bar_at) == _expected_closed_bar_open(td, now)


def typec_previews(cfg, states, now=None):
    """{name: {type, market, weights, rebalance_at, bar_at, bar_date}} for picked Type C strategies whose
    report row has no live weights yet: the last row of their latest backtest
    (strategies/<name>/backtest_state.json, lib/runner._typec_preview), shown by the page as a
    preview. Only while that file's code_hash is the current strategy.py's — strategy.py only:
    a file the strategy reads beside it, or a later lib, is not compared — and never for a
    strategy on US-stock prices. Only while its bar is still the newest closed one at report
    time (_preview_is_latest; Wei: a preview shows the latest data or nothing) — a backtest that
    was current when written goes stale a bar later. Display only — nothing reads it to trade."""
    amounts = cfg.get("amounts") if isinstance(cfg, dict) else None
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    out = {}
    for name in (amounts if isinstance(amounts, dict) else {}):
        if not isinstance(name, str) or isinstance((states.get(name) or {}).get("weights"), dict):
            continue
        d = os.path.join(WORKSPACE, "strategies", name)
        data = _read_json(os.path.join(d, "backtest_state.json"))
        if not isinstance(data, dict) or not isinstance(data.get("code_hash"), str):
            continue
        try:
            with open(os.path.join(d, "strategy.py"), "rb") as f:
                src = f.read()
        except OSError:
            continue
        markets = _price_markets(src)
        # US-stock prices: no live portfolio (Type C) on them, so no preview of one; forex: backtest only
        if not _same_code(src, data["code_hash"]) or "us_stock" in markets or "forex" in markets:
            continue
        weights = _portfolio_weights(data.get("weights"))
        try:
            bar_at, ra = int(data.get("bar_at")), int(data.get("rebalance_at"))
        except (TypeError, ValueError):
            continue
        td = _ac_interval(name)
        if weights is None or td is None or not _preview_is_latest(bar_at, markets, td, now):
            continue
        out[name] = {"type": "portfolio", "market": _strategy_market(name), "weights": weights,
                     "rebalance_at": ra if ra > 0 else None, "bar_at": bar_at,
                     "bar_date": _bar_date(bar_at, markets)}
    return out


# backtest_previews: besides the picked strategies, the most recently backtested ones — the
# save dialog needs a draft's preview, a draft is what was just backtested, and the report is
# size-capped by the api (PORTFOLIO_WEIGHTS_MAX)
PREVIEW_EXTRA_MAX = 5
# `signal_preview` runs of this process (command_listener._signal_mark): {name: {status: queued /
# running / ok / failed, at, err?, why?}}. A computed one keeps its backtest_previews row for
# SIGNAL_PREVIEW_KEEP_S, whatever the drafts' cap.
SIGNAL_PREVIEW = {}
SIGNAL_PREVIEW_KEEP_S = 900


def signal_preview_items(now=None):
    now = time.time() if now is None else now
    return {n: dict(v) for n, v in list(SIGNAL_PREVIEW.items())
            if v["status"] in ("queued", "running") or now - v["at"] <= SIGNAL_PREVIEW_KEEP_S}


_PREVIEW_SYM_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def _finite_pos(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and x > 0 else None


def backtest_previews(cfg, states, now=None):
    """{name: preview} for the save dialog (and, `latest` only, the amounts table): every
    strategy's backtest_state.json (lib/runner._typec_preview / _typea_preview) whose code_hash is
    the current strategy.py's. Names: the picked ones with no live
    signal yet (Type C: no live weights; Type A: no state.json) plus the PREVIEW_EXTRA_MAX most
    recently written files of strategies not picked that pass the checks below (a file whose code
    no longer matches must not take a draft's slot) — those are drafts, and a stale state.json of
    an unpicked one is not what a save would compute. US-stock prices: a daily Type A on US
    prices alone whose symbol is a pair (what the save gate lets go live). `latest` = its bar is still the newest closed one
    (_preview_is_latest); the dialog uses either and names the bar.
      Type C: {type: portfolio, market, weights, closes, rebalance_at, bar_at, bar_date, latest}
      Type A: {type: signal, symbol, market, position, close, bar_at, bar_date, latest}
    Both may carry raw_closes {SYM: unadjusted close} for Taiwan stocks (the dialog's share count).
    `daily_tw` / `daily_us` = a Taiwan / US daily bar (the dialog says "close" on bar_date instead
    of a time). Display only."""
    amounts = cfg.get("amounts") if isinstance(cfg, dict) else None
    amounts = amounts if isinstance(amounts, dict) else {}
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    root = os.path.join(WORKSPACE, "strategies")
    names = []
    for name in amounts:
        st = states.get(name) if isinstance(name, str) else None
        if isinstance(name, str) and not st:
            names.append(name)
        elif isinstance(name, str) and isinstance(st, dict) and st.get("symbol") is None \
                and not isinstance(st.get("weights"), dict):
            names.append(name)
    extra = []
    try:
        entries = os.listdir(root)
    except OSError:
        entries = []
    for name in entries:
        if name in amounts:
            continue
        mt = _mtime(os.path.join(root, name, "backtest_state.json"))
        if mt is not None:
            extra.append((mt, name))
    asked = [n for n, v in signal_preview_items().items() if v["status"] == "ok" and n not in names and n not in amounts]
    names += asked
    picked = len(names)
    names += [n for _mt, n in sorted(extra, reverse=True) if n not in asked]
    out, drafts = {}, 0
    for i, name in enumerate(names):
        if i >= picked and drafts >= PREVIEW_EXTRA_MAX:
            break
        d = os.path.join(root, name)
        data = _read_json(os.path.join(d, "backtest_state.json"))
        if not isinstance(data, dict) or not isinstance(data.get("code_hash"), str):
            continue
        try:
            with open(os.path.join(d, "strategy.py"), "rb") as f:
                src = f.read()
        except OSError:
            continue
        markets = _price_markets(src)
        # forex prices: backtest only, the save refuses them (command_listener._fx_refusal)
        if not _same_code(src, data["code_hash"]) or "forex" in markets:
            continue
        try:
            bar_at = int(data.get("bar_at"))
        except (TypeError, ValueError):
            continue
        td = _ac_interval(name)
        if td is None:
            continue
        # US prices: only what the save gate lets go live (command_listener._us_signal_refusal's
        # first checks) — a daily Type A on US prices alone, trading a pair (the stock perp)
        if "us_stock" in markets and (markets != {"us_stock"} or td != timedelta(days=1)
                                      or data.get("type") != "signal" or not _pair_quote(data.get("symbol"))):
            continue
        row = {"bar_at": bar_at, "bar_date": _bar_date(bar_at, markets),
               "latest": _preview_is_latest(bar_at, markets, td, now),
               "daily_tw": bool(markets) and markets <= _TAIPEI_MARKETS and td == timedelta(days=1),
               # US daily (the only US preview sent): bar_date is the New York trading date
               "daily_us": markets == {"us_stock"},
               "market": _strategy_market(name)}
        if data.get("type") == "signal":
            sym, close = data.get("symbol"), _finite_pos(data.get("close"))
            try:
                pos = float(data.get("position"))
            except (TypeError, ValueError):
                continue
            if not isinstance(sym, str) or not _PREVIEW_SYM_RE.match(sym) or not math.isfinite(pos):
                continue
            row.update({"type": "signal", "symbol": sym, "position": pos})
            if close is not None:
                row["close"] = close
        else:
            weights = _portfolio_weights(data.get("weights"))
            if weights is None:
                continue
            try:
                ra = int(data.get("rebalance_at"))
            except (TypeError, ValueError):
                ra = 0
            raw = data.get("closes") if isinstance(data.get("closes"), dict) else {}
            closes = {}
            for k, v in raw.items():
                ksym, px = str(k).replace("-", "").upper(), _finite_pos(v)
                if ksym in weights and px is not None:
                    closes[ksym] = px
            row.update({"type": "portfolio", "weights": weights, "closes": closes,
                        "rebalance_at": ra if ra > 0 else None})
        # Taiwan stocks' unadjusted close (lib/runner._preview_raw_closes): shares are sized at it
        rc = data.get("raw_closes") if isinstance(data.get("raw_closes"), dict) else {}
        held = {row["symbol"]} if row["type"] == "signal" else set(row["weights"])
        raw = {str(k): _finite_pos(v) for k, v in rc.items() if str(k) in held and _finite_pos(v) is not None}
        if raw:
            row["raw_closes"] = raw
        out[name] = row
        drafts += i >= picked
    return out


def signals_frozen(cfg):
    """{since, pending} while the scheduler holds every Type A/C signal still
    (command_listener._signals_frozen: no venue bound, an unbind's reconciler
    may still be running), else None. `since` is when it froze; `pending` the
    picked Type A/C names with no state.json at all — picked after the freeze,
    so they have no row in `states`, and a page must draw them as "no signal
    yet", never as a 0 position. Type B has no signal to draw and is never listed. Rows already in `states` keep the value and
    updated_at of the moment it froze."""
    doc = _read_json(os.path.join(WORKSPACE_STATE, "signals_frozen.json"))
    if not isinstance(doc, dict):
        return None
    try:
        since = int(doc.get("since"))
    except (TypeError, ValueError):
        since = None
    amounts = (cfg or {}).get("amounts") if isinstance(cfg, dict) else None
    pending = sorted(
        n for n in (amounts if isinstance(amounts, dict) else {})
        if isinstance(n, str)
        and not os.path.isfile(os.path.join(WORKSPACE, "strategies", n, "state.json"))
        and _ac_interval(n) is not None)
    return {"since": since, "pending": pending}


# Settlement currency of a strategy's amount, for the amounts table's unit (designer spec
# 0124-review/units-research-and-spec.md §3.1 layer 2). Only what is known for sure: a
# crypto pair's quote suffix from this list, TWD for every Taiwan market, USD for bare US
# tickers (strategy_quote_ccy). A bare "USD" suffix (BTCUSD) is NOT read as coin-margined
# BTC: no lib in this workspace trades a coin-margined contract, so that would be a guess —
# null instead.
QUOTE_SUFFIXES = ("FDUSD", "USDT", "USDC", "BUSD")
_MARKET_QUOTE = {"tw_stock": "TWD", "tw_index_futures": "TWD", "tw_stock_futures": "TWD"}
_quote_cache = {}  # strategy.py path -> ((mtime, size), (market, SYMBOL, uses_us, UNIVERSE)) — ast.parse once per edit
# A bare US ticker (AMZN, BRK.B): no quote suffix, so not a crypto pair
_US_TICKER_RE = re.compile(r"[A-Z][A-Z.\-]{0,9}")
_FX_PAIR_RE = re.compile(r"[A-Z]{6}(?:=X)?")   # = lib.data._fx_symbol


def _pair_quote(sym):
    s = re.sub(r"[^A-Z0-9]", "", str(sym or "").upper())
    for q in QUOTE_SUFFIXES:
        if s.endswith(q) and len(s) > len(q):
            return q
    return None


def _universe_const(src):
    """The strategy file's module-level UNIVERSE as Python ends up with it: the LAST plain or
    annotated assignment (same rule as lib/paper_data._consts), when that is a literal list /
    tuple of strings (TEMPLATE_C's shape). A computed last value, or any `UNIVERSE += …`
    after it, is None — never an earlier literal."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return None
    out = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        elif isinstance(node, ast.AugAssign):
            targets, value = [node.target], None
        else:
            continue
        if not any(isinstance(t, ast.Name) and t.id == "UNIVERSE" for t in targets):
            continue
        try:
            v = ast.literal_eval(value) if value is not None else None
        except (ValueError, TypeError, SyntaxError):
            v = None
        out = list(v) if isinstance(v, (list, tuple)) and v and all(isinstance(x, str) for x in v) else None
    return out


def strategy_quote_ccy(name, state):
    """The currency `name`'s amount is in, or None when it cannot be told for sure.
    Market from the strategy file (strategy_reporter.strategy_market: its lib.data price
    fetchers); crypto symbols from state.json (Type A `symbol`, Type C every `weights`
    key — all must agree), else the file's literal SYMBOL (US prices: else its literal
    UNIVERSE, so a Type C that has not ticked yet is not left unknown). US-stock prices: the traded symbols'
    common quote suffix (NVDAUSDT → USDT), bare tickers → USD; next to crypto
    ones, trading only bare tickers (no quote suffix) → USD. Other mixed markets, mixed quotes,
    global futures, user data → None."""
    path = os.path.join(WORKSPACE, "strategies", name, "strategy.py")
    try:
        st = os.stat(path)
        sig = (st.st_mtime, st.st_size)
        hit = _quote_cache.get(path)
        if hit and hit[0] == sig:
            market, file_symbol, uses_us, universe = hit[1]
        else:
            import strategy_reporter
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
            market = strategy_reporter.strategy_market(src)
            fetchers, file_symbol = strategy_reporter._referenced_fetchers(src)
            # US prices next to crypto filters only: a TW or global-futures leg could be the
            # bare-letter symbol traded (TXF, CDF, CL), so that mix stays unknown
            kinds = {strategy_reporter._PRICE_FETCHERS[n] for n in fetchers}
            uses_us = "us_stock" in kinds and kinds <= {"us_stock", "crypto"}
            universe = _universe_const(src)
            _quote_cache[path] = (sig, (market, file_symbol, uses_us, universe))
    except Exception:
        return None
    if market in _MARKET_QUOTE:
        return _MARKET_QUOTE[market]
    state = state if isinstance(state, dict) else {}
    weights = state.get("weights")
    # what is traded: live weights, else the live / literal SYMBOL, else (a Type C not yet
    # ticked) its literal UNIVERSE
    if isinstance(weights, dict) and weights:
        syms = list(weights)
    elif state.get("symbol") or file_symbol or not universe:
        syms = [state.get("symbol") or file_symbol]
    else:
        syms = universe
    if market == "forex":
        # a pair as Yahoo spells it (USDJPY=X, or the bare USDJPY the fetcher accepts): the quote
        # currency is its last three letters
        quotes = {x.upper()[3:6] if isinstance(x, str) and _FX_PAIR_RE.fullmatch(x.upper()) else None
                  for x in syms}
        return quotes.pop() if len(quotes) == 1 and None not in quotes else None
    if market == "us_stock":
        # US prices as the signal, an exchange's stock perp traded (NVDA → NVDAUSDT): the amount
        # is in what is traded. Bare tickers (AAPL) → USD; a mix of the two → None
        quotes = {_pair_quote(x) for x in syms}
        if quotes == {None}:
            return "USD"
        return quotes.pop() if len(quotes) == 1 else None
    if market == "mixed" and uses_us:
        # BTCUSD is a crypto pair read as unknown above, not a ticker
        bare = all(isinstance(x, str) and _US_TICKER_RE.fullmatch(x.upper()) and not _pair_quote(x)
                   and not x.upper().endswith("USD") for x in syms)
        return "USD" if bare else None
    if market != "crypto":
        return None
    if isinstance(weights, dict) and weights:
        quotes = {_pair_quote(k) for k in weights}
        return quotes.pop() if len(quotes) == 1 else None
    return _pair_quote(state.get("symbol") or file_symbol)


def quote_ccys(cfg):
    """{name: currency | None} for every picked strategy and every one with a state.json
    — strategies picked but never ticked included (they have no `states` row)."""
    amounts = (cfg or {}).get("amounts") if isinstance(cfg, dict) else None
    names = set(n for n in (amounts if isinstance(amounts, dict) else {}) if isinstance(n, str))
    root = os.path.join(WORKSPACE, "strategies")
    try:
        names |= {n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, "state.json"))}
    except OSError:
        pass
    return {n: strategy_quote_ccy(n, _read_json(os.path.join(root, n, "state.json")))
            for n in sorted(names) if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n)}


def recent_orders():
    path = os.path.join(WORKSPACE, "manager", "orders.jsonl")
    try:
        with open(path) as f:
            # wider than the screen: an unconfirmed send and its late fill must both be in
            # the window, or the pair straddles the cut and shows as two rows
            lines = f.readlines()[-ORDERS_PAIR_TAIL:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return pair_unconfirmed_orders(out, _audit_events)[-ORDERS_TAIL:]


# The trade history's one rule for an order a hand-wired venue (群益, 統一) took
# without reporting the fill in time (manager/reconciler parks it). Every surface
# (desktop, web workspace, App) reads this report's `orders`, so the pairing lives
# here and nowhere else (.claude/docs/cross-surface-parity.md). orders.jsonl itself
# stays as written: it is the self_ledger book, replayed line by line.
#   row A  the send: a leg that reported 0 filled (the parked leg is always written
#          that way). Never "short of signed_diff": the row's signed_diff is the
#          request before rounding, the reduce cap and a 統一 flip's deferred entry,
#          so fully filled rows fall short of it all the time
#   row B  lib.portfolio.book_late_fill: `late_fill`, the month contract, maybe a price
#   audit  unfilled_order_cleared: the account never moved, the order did not fill
# `fill_state` on the rows it concerns:
#   "late"         A merged into B's place (B's ts and legs: contract, price; A's
#                  asset_spec / contributors); signed_diff = the lots that filled
#   "unconfirmed"  A with neither: still parked, dropped as the user's after a HALT,
#                  or sent by a lib older than the parking (no claim ever came)
#   "unfilled"     A the account showed never filled
# A partial fill (a leg with 1 of 2 lots) is not an A: it reads as the fill it is,
# and its late remainder stays its own "late" row.
# B's ts, not A's: api agent_overview dedups orders on ts, so the late fill still
# lands as its own order event the way it did before the pairing.
# A late fill pairs with the nearest earlier unpaired A of the same venue, symbol
# and side. Known limit: 統一 claims one contract's parked legs as a single net B;
# a second A of that contract stays "unconfirmed" (entries wait while lots are
# parked, so only an opposite-side close can be parked beside an entry).
ORDERS_PAIR_TAIL = 100
_AUDIT_TAIL_BYTES = 256 * 1024


def _legs(o):
    legs = o.get("legs") if isinstance(o, dict) else None
    return [l for l in legs if isinstance(l, dict)] if isinstance(legs, list) else []


def _leg_lots(legs):
    try:
        return sum(abs(float(l.get("executed_qty") or 0)) for l in legs)
    except (TypeError, ValueError):
        return None


def _is_unconfirmed_send(o):
    return (isinstance(o, dict) and not o.get("late_fill") and "fill_state" not in o
            and venue_traits.has(venue_traits.venue_of(o.get("exchange")), "hand_wired")
            and any(isinstance(l.get("executed_qty"), (int, float)) and not isinstance(l["executed_qty"], bool)
                    and l["executed_qty"] == 0 for l in _legs(o)))


def _audit_events(names):
    """Rows of state/audit.jsonl's tail whose event is in `names` (append-only, lib/guard).
    Only the last 256 KB: a clear that has scrolled out leaves its row "unconfirmed",
    never the other way round — the cut can only under-claim."""
    path = os.path.join(WORKSPACE_STATE, "audit.jsonl")
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - _AUDIT_TAIL_BYTES))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    if size > _AUDIT_TAIL_BYTES:
        lines = lines[1:]  # the seek landed mid-line
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("event") in names:
            out.append(row)
    return out


def pair_unconfirmed_orders(rows, audit_events):
    """`rows` in file order; `audit_events(names)` → audit rows, called only when an
    unpaired A is left. Rows it does not concern come back as the same objects."""
    out = []
    for o in rows:
        if not (isinstance(o, dict) and o.get("late_fill")):
            out.append(o)
            continue
        side = o.get("action")
        hit = next((i for i in range(len(out) - 1, -1, -1)
                    if _is_unconfirmed_send(out[i]) and out[i].get("action") == side
                    and out[i].get("exchange") == o.get("exchange") and out[i].get("symbol") == o.get("symbol")), None)
        if hit is None:
            out.append(dict(o, fill_state="late"))
            continue
        a = out.pop(hit)
        legs = [l for l in _legs(a) if _leg_lots([l])] + _legs(o)
        lots = _leg_lots(legs) or 0.0
        out.append(dict(a, ts=o.get("ts"), sent_ts=a.get("ts"), legs=legs, late_fill=True, fill_state="late",
                        signed_diff=-lots if side == "SELL" else lots))
    pending = [i for i, a in enumerate(out) if _is_unconfirmed_send(a)]
    if not pending:
        return out
    for i in pending:
        out[i] = dict(out[i], fill_state="unconfirmed")
    for ev in audit_events({"unfilled_order_cleared"}):
        at = _naive_utc(ev.get("ts"))
        try:
            side = "BUY" if float(ev.get("lots")) > 0 else "SELL"
        except (TypeError, ValueError):
            continue
        for i in reversed(pending):
            a, t = out[i], _naive_utc(out[i].get("ts"))
            if (at is not None and t is not None and t <= at and a["fill_state"] == "unconfirmed"
                    and a.get("action") == side and a.get("exchange") == ev.get("venue")
                    and a.get("symbol") == ev.get("symbol")):
                out[i] = dict(a, fill_state="unfilled")
                break
    return out


# Case-insensitive: the web writes uppercase ({ID}_API_KEY), but shipped
# integrations are not consistent — sinopac_api_key is lowercase — and a venue
# the scan misses is invisible to the workspace page (no readiness, no
# finish-the-integration prompt).
# No value requirement and no value capture: an empty `FOO_API_KEY=` still
# counts as a venue (matching command_listener / account_reader — the account
# read then fails VISIBLY instead of the venue silently vanishing), and the
# key's value must never sit in a match group waiting for a debug print.
# PASSWORD/PASSPHRASE joined SECRET_KEY 2026-08-14 to mirror command_listener's
# _venue_cred_ids fix (audit B6): Capital's pair shape is {ID}_API_KEY +
# {ID}_PASSWORD, which this regex used to miss entirely, so venues() always
# reported `pair: false` for a venue the reconciler already treats as bound
# (web papers over that with a manual-venue workaround, see cxSpec below).
# No crypto CX_VENUES entry uses a lone _PASSWORD as its secret field (all use
# _SECRET_KEY / _PASSPHRASE — web/app/main/templates/agent/workspace.html
# CX_VENUES, checked 2026-08-14), so this can't newly mispair any of those.
_ENV_CRED_RE = re.compile(
    r"^\s*([A-Za-z0-9_]+)_(API_KEY|SECRET_KEY|PASSWORD|PASSPHRASE)\s*=", re.IGNORECASE
)
# blave_api_key / blave_secret_key are the platform's own data-API credentials
# (written at first boot), not an exchange — never report "blave" as a venue.
_RESERVED_PREFIXES = {"BLAVE"}


_venues_unread = False  # the last venues() call found .env but could not read it

# = lib/accounts._DEMO_NAMES (tests/check_report_demo_flag.py); every other venue's switch is {VENUE}_DEMO
_DEMO_NAMES = {"gateio": ("GATEIO_DEMO", "GATE_DEMO")}
_SCOPED_ID_RE = re.compile(r"([a-z0-9]{2,20})__(a[0-9]{1,3})")


def _demo_account(account_id, env):
    """Does this account trade on the venue's demo or test network: True / False, None = cannot tell. `env` = .env
    as lib/accounts reads it. Reporting only — the libs decide their hosts themselves."""
    m = _SCOPED_ID_RE.fullmatch(account_id)
    venue = m.group(1) if m else account_id
    if venue == "hyperliquid":
        # the switch is the process's, and this one may be started without it: the record of a testnet key says so too
        rec = _read_json(os.path.join(os.path.dirname(WORKSPACE), "credentials", "hyperliquid_public.json"))
        return (os.environ.get("BLAVE_HL_TESTNET") == "1"
                or isinstance(rec, dict) and rec.get("network") == "testnet")
    if venue == venue_traits.PRESIDENT:
        st = _read_json(os.path.join(WORKSPACE_STATE, "president_connect.json"))
        return {"test": True, "live": False}.get(st.get("env") if isinstance(st, dict) else None)
    if venue == venue_traits.SINOPAC:
        return False  # both connect flows only ever bind production
    names = _DEMO_NAMES.get(venue, (f"{venue.upper()}_DEMO",))
    if m:
        up = f"{venue.upper()}_"
        names = [f"{up}_{m.group(2).upper()}_{n[len(up):]}" for n in names if n.startswith(up)]
    return any(str(env.get(n, "")).lower() == "true" for n in names)


def venues():
    """{venue_id: {credentials, pair, order, account, demo}} discovered from the workspace .env.
    `demo` (_demo_account) is left out when it cannot be told.

    Scanning .env for `{PREFIX}_API_KEY` rather than keeping a fixed venue list
    here mirrors how the credentials get written in the first place: the web
    modal's cxSlug() derives the exact same {SLUG}_API_KEY / _SECRET_KEY /
    _PASSPHRASE names for a free-typed "other exchange", so this picks those up
    too without a second list to keep in sync with CX_VENUES.

    `order`/`account` mirror whether lib/order_{id}.py / lib/account_{id}.py
    ship on this machine — that is what actually lets the venue trade or read
    equity; storing the key is necessary but not sufficient for either.

    `pair` is the bound-venue rule (API_KEY + one of SECRET_KEY / PASSWORD /
    PASSPHRASE under the same ID — command_listener._venue_cred_ids'
    definition): only paired entries count as a bound venue. Single-key
    entries stay reported (pair: false) so a half-entered integration still
    shows up and its account-read failure is visible instead of the venue
    silently vanishing.
    """
    global _venues_unread
    path = os.path.join(WORKSPACE, ".env")
    _venues_unread = False
    try:
        lines = atomic_file.read_retry(_read_lines, path)  # command_listener replaces .env on every bind
    except FileNotFoundError:
        return {}
    except OSError:
        # there but unreadable (locked on Windows past the retries): {} as before, and build_report
        # says so — the desktop must not read it as "nothing bound" (twHeld)
        _venues_unread = True
        return {}
    lib_root = os.path.join(WORKSPACE, "lib")
    suffixes, env = {}, {}
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip("'\"")
        # a venue's own names first (venue_traits cred_env), same as command_listener
        own = venue_traits.cred_env(line.split("=", 1)[0]) if "=" in line else None
        if own:
            suffixes.setdefault(own[0].lower(), set()).add(own[1])
            continue
        m = _ENV_CRED_RE.match(line)
        # DATA_<SOURCE>_* = data-source keys (command_listener._DATA_CRED_PREFIX)
        if (m and m.group(1).upper() not in _RESERVED_PREFIXES
                and not m.group(1).upper().startswith("DATA_")):
            suffixes.setdefault(m.group(1).lower(), set()).add(m.group(2).upper())
    out = {}
    # still listed, so the keys can be unbound; account false = runtime/account_reader reads none
    unread = venue_traits.unread(WORKSPACE)
    for venue_id, sfx in suffixes.items():
        if "API_KEY" not in sfx:
            continue  # secret-only orphan: not an entry, same as before
        out[venue_id] = {
            "credentials": True,
            "pair": bool(sfx & {"SECRET_KEY", "PASSWORD", "PASSPHRASE"}),
            "order": os.path.isfile(os.path.join(lib_root, f"order_{venue_id}.py")),
            "account": (os.path.isfile(os.path.join(lib_root, f"account_{venue_id}.py"))
                        and venue_id not in unread),
        }
        demo = _demo_account(venue_id, env)
        if demo is not None:
            out[venue_id]["demo"] = demo
    return out


def _capital_order_identity_ok():
    """Verbatim mirror of manager/flatten.py's check — keep in step. The
    flatten 全部平倉 launches inherits THIS process's identity (the bridge;
    LocalSystem on Windows), so this is the question the button asks. Not
    imported from the workspace: runtime and workspace ship on different
    channels, and importing flatten.py would chdir the bridge. Same known
    false positive (schtasks without /rp → BATCH, still 602). The two bodies
    are pinned equal by tests/check_capital_flatten_identity.py."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        adv = ctypes.windll.advapi32
        # desktop app: SKCOM logs in as the signed-in user (the certificate is in their store) — any
        # account name, but only an INTERACTIVE logon; never the cloud's Administrator-only rule
        local = os.environ.get("BLAVE_AGENT_LOCAL") == "1"
        buf = ctypes.create_unicode_buffer(257)
        n = wintypes.DWORD(257)
        if not adv.GetUserNameW(buf, ctypes.byref(n)) or (not local and buf.value.lower() != "administrator"):
            return False
        # INTERACTIVE, BATCH, SERVICE
        for sddl in ("S-1-5-4",) if local else ("S-1-5-4", "S-1-5-3", "S-1-5-6"):
            sid = ctypes.c_void_p()
            if not adv.ConvertStringSidToSidW(sddl, ctypes.byref(sid)):
                return False
            member = wintypes.BOOL()
            try:
                ok = adv.CheckTokenMembership(None, sid, ctypes.byref(member))
            finally:
                ctypes.windll.kernel32.LocalFree(sid)
            if ok and member.value:
                return True
        return False
    except Exception:
        return False


# Cloud 群益 closes started as Administrator (command_listener._launch_flatten): the bridge runs as
# LocalSystem, and SKCOM only logs in under the password-logon Administrator the certificate was
# issued to. Off until a real 1-lot TMF close on a Windows test box has shown the order fills, that
# dropping the task does not end the flatten, that the worker beside it is not logged out, and that
# the password reaches no log (unbind-consistency-2026-11-05 §2 做法 A).
CAPITAL_ADMIN_FLATTEN_ON = False


def _capital_admin_password_on_file():
    """= command_listener._capital_admin_password's two sources hold a value. Only whether."""
    try:
        if os.path.getsize(os.path.join(os.path.dirname(WORKSPACE), "credentials", "rdp_password.txt")) > 0:
            return True
    except OSError:
        pass
    try:
        with open(os.path.join(WORKSPACE, ".env"), encoding="utf-8") as f:
            for line in f.read().splitlines():
                k, _, v = line.partition("=")
                if k.strip().casefold() == "admin_password" and v.strip():
                    return True
    except (OSError, ValueError):
        pass
    return False


def _cloud_windows():
    return os.name == "nt" and os.environ.get("BLAVE_AGENT_LOCAL") != "1"


def capital_admin_switch():
    """A cloud Windows bridge that can't send 群益 orders itself, but can start the flatten as
    Administrator. Desktop never: there the signed-in user is the identity."""
    return (CAPITAL_ADMIN_FLATTEN_ON and _cloud_windows() and not _capital_order_identity_ok()
            and _capital_admin_password_on_file())


def _capital_closable():
    return _capital_order_identity_ok() or capital_admin_switch()


def can_flatten(vens):
    """flatten.py present, and not a machine whose only closable venue is 群益
    under an identity that can't send 群益 orders — there the button would halt
    and close nothing, so the page offers 暫停 only. Mixed venues stay True:
    the crypto leg closes and flatten records the 群益 leg as not closed.
    Closable = flatten.py's own rule (key in .env + account AND order lib)."""
    if not os.path.isfile(os.path.join(WORKSPACE, "manager", "flatten.py")):
        return False
    closable = {vid for vid, v in (vens or {}).items() if v.get("account") and v.get("order")}
    only_identity_gated = bool(closable) and all(venue_traits.has(venue_traits.venue_of(v), "windows_identity")
                                                 for v in closable)
    return not (only_identity_gated and not _capital_closable())


def can_close_unbind(vens):
    """= command_listener._flatten_supports_unbind, and can_flatten."""
    try:
        with open(os.path.join(WORKSPACE, "manager", "flatten.py"), encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return False
    return ("last_flatten.json" in src and '"--request-id"' in src and '"--venues"' in src
            and can_flatten(vens))


def txf_close_refuses():
    """The workspace's flatten.py sends a shut 台指期's close and reports a refusal as a failure
    (manager/flatten._refuse_tw_futures, Wei 11-15) instead of deferring it to the open: the
    pages' unbind box offers the close while 台指期 is shut only when this is true (this runtime
    then skips its market_closed precheck); a cloud machine updates its lib on its own day."""
    try:
        with open(os.path.join(WORKSPACE, "manager", "flatten.py"), encoding="utf-8") as f:
            return "def _refuse_tw_futures(" in f.read()
    except OSError:
        return False


def _never_ordered(account, several):
    """= lib/close_state.never_ordered (the reporter imports no workspace code; tests/check_close_state.py pins the
    two equal): Blave never sent an order on this account. Anything that does not read = False."""
    def rows_of(path):
        try:
            doc = atomic_file.load_json(path, encoding="utf-8")
        except FileNotFoundError:
            return {}
        if not isinstance(doc, dict):
            raise ValueError("not an object")
        return doc

    scoped = account if _SCOPED_ACCOUNT_RE.match(account) else None
    st = _account_state(account)
    try:
        seed = rows_of(os.path.join(WORKSPACE, "manager", "ledger_seed.json"))
        if seed.get("pending") or any(not several or (r.get("venue") or None) in (None, account)
                                      for r in (seed.get("symbols") or {}).values()):
            return False
        if rows_of(os.path.join(st, "order_unconfirmed.json")):
            return False
        if rows_of(os.path.join(st, "book_check.json")).get("rows"):   # a fill the order log may miss
            return False
        if any(_broker_parked(b) for b in (venue_traits.PRESIDENT, venue_traits.CAPITAL, venue_traits.SINOPAC, venue_traits.FUBON)):
            return False
        try:
            if any(n.endswith(".json") for n in os.listdir(os.path.join(st, "execution", "inflight"))):
                return False
        except FileNotFoundError:
            pass
        with open(os.path.join(WORKSPACE, "manager", "orders.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    whose = json.loads(line).get("account")
                    if (whose if isinstance(whose, str) and _SCOPED_ACCOUNT_RE.match(whose) else None) == scoped:
                        return False
    except FileNotFoundError:   # orders.jsonl: every other file answers for itself above
        pass
    except Exception:
        return False
    return True


CLOSE_STATE_READ_S = 900   # an account read older than this says nothing about the key now


def _book_may_miss_fill(account):
    """The account's state/book_check.json names a symbol whose fill the order log may miss (lib/portfolio
    _note_missing_fill, _note_unwritten_fill): a book that reads as empty does not say nothing is held."""
    doc = _read_json(os.path.join(_account_state(account), "book_check.json"))
    return isinstance(doc, dict) and bool(doc.get("rows"))


def last_reconcile(account=""):
    """The account's last reconcile snapshot, None = none yet, or the one there is of the exchange or account it left
    (command_listener._leave_snapshot): the file stays for the reconciler's own guard, the pages must not take its book
    for the new account's."""
    last = _read_json(os.path.join(WORKSPACE, p("manager/last_reconcile.json", account)))
    left = _read_json(os.path.join(_account_state(account), "last_reconcile_left.json"))
    ts = left.get("ts") if isinstance(left, dict) else None
    return None if ts and isinstance(last, dict) and last.get("ts") == ts else last


def _book_reads_empty(account):
    """(the page finds no position in the book of the account's last snapshot, that book holds spot). The page counts
    no spot row (trade.js trUbPositions), and the close sells the spot the book has (manager/flatten._flatten_spot). No
    snapshot or no book is not empty: the page says it could not read."""
    last = last_reconcile(account)
    book = last.get("ledger") if isinstance(last, dict) else None
    if not isinstance(book, dict):
        return False, False
    held = [k for k, r in book.items() if isinstance(r, dict) and (r.get("size") or r.get("qty"))]
    return all(k.lower().endswith("@spot") for k in held), bool(held)


def _parked(path):
    """The file (order_unconfirmed.json, a broker's own <broker>_pending_sent.json) holds an order. One that does not read,
    or is no object, may (lib/unconfirmed._read, reconciler.PendingUnreadable: a close stops on it and keeps the keys)."""
    try:
        return atomic_file.load_json(path, encoding="utf-8") != {}
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


def _broker_parked(venue):
    """An order sent to this broker is parked: in its park file, or beside it in what that file could not take — the
    `.unsaved` rows and one `.unparked` file per send (lib/president_vault.park_side, unparked_files). A side file with
    only settled marks left counts too, unlike in lib/close_state: the page then asks the machine, which answers."""
    name = f"{venue}_pending_sent.json"
    if any(_parked(os.path.join(WORKSPACE_STATE, name + tail)) for tail in ("", ".unsaved")):
        return True
    try:
        return any(n.startswith(name + ".") and n.endswith(".unparked") for n in os.listdir(WORKSPACE_STATE))
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _order_still_out(account):
    """An order of the account's may have filled and is not in its book yet: parked, being sent or worked, or sent to
    its own broker and not booked. No age asked of an in-flight marker: the round writes its snapshot, orders in it,
    before the first marker, and the page already takes an empty book beside orders as not read."""
    st = _account_state(account)
    if _parked(os.path.join(st, "order_unconfirmed.json")) or _broker_parked(venue_traits.venue_of(account)):
        return True
    try:
        return any(n.endswith(".json") for n in os.listdir(os.path.join(st, "execution", "inflight")))
    except OSError:
        return False


def _order_log_torn():
    """A line of manager/orders.jsonl is not a row. The reconciler notes the symbols it may be a fill of only after it
    has read the account, so with a refused key book_check.json stays empty. Which account's line it is, the machine
    asks when the close is pressed (lib/close_state.state)."""
    try:
        with open(os.path.join(WORKSPACE, "manager", "orders.jsonl"), encoding="utf-8", errors="replace") as f:
            return any(line.strip() and not isinstance(_json_or_none(line), dict) for line in f)
    except OSError:
        return False


def _record_unplaced(account, bound):
    """A record names no account and may be `account`'s: two or more original accounts are bound here
    (lib/portfolio._whose_unnamed), so it is in neither book. One that the symbol's other fills do place counts too: the
    machine asks when the close is pressed, as for a line that does not read."""
    if _SCOPED_ACCOUNT_RE.match(account) or sum(not _SCOPED_ACCOUNT_RE.match(a) for a in bound) < 2:
        return False
    seed = _read_json(os.path.join(WORKSPACE, "manager", "ledger_seed.json"))
    seed = seed if isinstance(seed, dict) else {}
    own = str((seed.get("account_seeded_at") or {}).get(account) or "")   # what this account's own baseline already covers
    since = own or str(seed.get("seeded_at") or "")
    if any(isinstance(r, dict) and not r.get("venue") and str(r.get("ts") or "") >= own
           for r in (seed.get("symbols") or {}).values()):
        return True
    try:
        with open(os.path.join(WORKSPACE, "manager", "orders.jsonl"), encoding="utf-8", errors="replace") as f:
            rows = (_json_or_none(line) for line in f if line.strip())
            return any(isinstance(r, dict) and r.get("symbol") and not (r.get("account") or r.get("exchange"))
                       and str(r.get("ts") or "") > since for r in rows)
    except OSError:
        return False


def _json_or_none(line):
    try:
        return json.loads(line)
    except ValueError:
        return None


def close_state(vens, own_only):
    """{exchange, or account id with several: "nothing" | "check" | "blocked"} for the unbind box. "nothing": Blave has
    nothing of its own there to close. "check": an empty book on the page is not "no positions": it may miss a fill (noted;
    or the key is refused and a line of the order log does not read or a record names no account; or an order is still
    out), or it holds spot. The
    box asks whether to close first. "blocked": the last account read says the exchange takes no order from this key (the
    lib's key_permission tag: a refused key, an account setting it does not support). "check" goes before "blocked": a
    page that shows an empty book as nothing to close would never ask the machine. Every other account is left out: the
    box as before. A hint for the page; the machine asks again when 平倉並解除 is pressed
    (command_listener._nothing_closes) and says itself that a refused key closes nothing."""
    if not own_only:
        return {}
    ids = account_ids(vens)
    several = ids is not None
    ids = [a for a, bound in ids.items() if bound] if several else [v for v, r in (vens or {}).items() if r.get("pair")]
    doc = _read_json(os.path.join(WORKSPACE, "manager", "account.json"))
    doc = doc if isinstance(doc, dict) else {}
    read = doc.get("venues") if isinstance(doc.get("venues"), dict) and _fresh(doc.get("read_at"), CLOSE_STATE_READ_S) else {}
    out, torn = {}, None
    for a in ids:
        if _never_ordered(a, several):
            out[a] = "nothing"
            continue
        empty, spot = _book_reads_empty(a)
        if _book_may_miss_fill(a) or (empty and (spot or _order_still_out(a))):
            out[a] = "check"
            continue
        e = read.get(a) if isinstance(read.get(a), dict) else {}
        err = e.get("error") if isinstance(e.get("error"), dict) else {}
        if str(err.get("msg") or "").startswith("[order_reject:key_permission]") \
                and not venue_traits.has(venue_traits.venue_of(a), "hand_wired"):
            torn = _order_log_torn() if torn is None else torn
            out[a] = "check" if torn or _record_unplaced(a, ids) else "blocked"
    return out


def unbind_clears_book():
    """An unbind the page sends with `clear_book: true` empties that venue's book here:
    this runtime honours the flag (command_listener._cmd_credentials_remove,
    close_then_unbind, a bind's eviction) whenever the workspace lib has
    reset_venue_book. A page that sends the flag says a rebound account's positions are
    manual only when this is true; one that does not send it (desktop ≤0.1.47) never
    clears, whatever this says."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), encoding="utf-8") as f:
            return "def reset_venue_book(" in f.read()
    except OSError:
        return False


def manual_close_venues(vens):
    """Bound venues a flatten here can't close (= command_listener._manual_venues)."""
    looks = [v for v in (vens or {}) if venue_traits.only_read(venue_traits.venue_of(v))]
    gated = [v for v in (vens or {}) if venue_traits.has(venue_traits.venue_of(v), "windows_identity")]
    return sorted(looks if not gated or _capital_closable() else looks + gated)


def _small_json(path, limit=64 * 1024):
    """A dict from a state file the machine writes, or None (absent, unreadable, oversized)."""
    try:
        if os.path.getsize(path) > limit:
            return None
        d = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def unbind_after_close_view(account=None):
    """The close_then_unbind marker. One account's (it names `account`) only under that account in
    trade_accounts; the top-level field is the machine's (no `account`), as before."""
    m = _small_json(os.path.join(WORKSPACE_STATE, "unbind_after_close.json"))
    if not m or m.get("account") != account:
        return None
    return {k: m.get(k) for k in ("venues", "closing", "manual", "at", "request_id", "held", "why", "held_at")}


def txf_session(now=None):
    """Loaded by path into a private module, its skew file pointed at this workspace: the
    reporter never imports lib (cwd is not the workspace here, and tw_clock reads a relative path)."""
    path = os.path.join(WORKSPACE, "lib", "tw_clock.py")
    if not os.path.isfile(path):
        return None
    try:
        import secret_imports
        tc = secret_imports.load_source("_report_tw_clock", path)  # from source, never a planted __pycache__ entry
        tc.SKEW_PATH = os.path.join(WORKSPACE_STATE, "clock_skew.json")
        now = time.time() if now is None else now
        s = tc.skew(now) or 0
        real = now - s
        is_open = tc.in_session(real)
        return {"open": bool(is_open), "next_open": None if is_open else int(tc.next_open(real) + s)}
    except Exception:
        return None


def _fresh(ts, window=HEARTBEAT_STALE_S):
    return bool(ts and (time.time() - ts) < window)


def _gated_marker_fresh(hb):
    """The running reconciler proved it honours the restart record: its
    state/heartbeat/reconciler.gated (touched with the heartbeat each round, by
    the gated version only) is as fresh as the heartbeat. Same test as
    command_listener._reconciler_gated for a running reconciler."""
    marker = _mtime(os.path.join(WORKSPACE_STATE, "heartbeat", "reconciler.gated"))
    return bool(hb and marker and marker >= hb - 10)


# Type A/C = strategy.py declares a valid INTERVAL and the workspace has
# wait_for_bar.py: the same test command_listener._strategy_has_interval uses to
# hand a strategy to the in-process scheduler. Value format and bar alignment
# are wait_for_bar.py's (_INTERVAL_RE / _expected_closed_bar_open).
_AC_INTERVAL_RE = re.compile(r'^\s*INTERVAL\s*=\s*["\']([^"\']+)["\']', re.M)
_AC_INTERVAL_VALUE_RE = re.compile(r"^(\d+)(min|m|h|d|w)$")
_AC_UNIT = {"min": "minutes", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def _ac_interval(name):
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            m = _AC_INTERVAL_RE.search(f.read())
    except OSError:
        return None
    v = _AC_INTERVAL_VALUE_RE.match(m.group(1)) if m else None
    if not v:
        return None
    try:
        td = timedelta(**{_AC_UNIT[v.group(2)]: int(v.group(1))})
    except OverflowError:
        return None
    return td if td > timedelta(0) else None  # "0m" would divide by zero below


def _naive_utc(iso):
    try:
        t = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return None
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


# = workspace manager/wait_for_bar._TW_STOCK_DAILY_FETCHERS (tests/check_tw_stock_bar_calendar)
_TW_STOCK_DAILY_FETCHERS = frozenset((
    "fetch_twstock_price", "fetch_twstock_price_adj", "fetch_twstock_price_batch",
    "fetch_twstock_price_adj_batch", "fetch_twstock_wide"))


def _tw_stock_daily(name, cfg):
    """= workspace wait_for_bar._tw_stock_daily: only TWSE/TPEx stock daily prices (not
    fetch_twstock_ohlcv), not sized in contracts. Its expected 1d bar skips weekends, and
    wait_for_bar writes no bar_wait file there to show it checked."""
    import strategy_reporter as sr
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError:
        return False
    spec = ((cfg or {}).get("asset_specs") or {}).get(name)
    if isinstance(spec, dict) and spec.get("type") == "futures_contracts":
        return False
    return (sr.strategy_market(src) == "tw_stock"
            and sr._referenced_fetchers(src)[0] <= _TW_STOCK_DAILY_FETCHERS)


def _recomputed_since(down_to, cfg, vens):
    """Every funded Type A/C strategy's signal is current as of the boot: its
    last processed bar is at least the bar that had just closed when the
    machine came back (down_to) — i.e. it has run on everything that existed
    then, before or after the reboot. The literal "processed bar ≥ boot time"
    would wait up to two whole bars (a 1d strategy: two days), because a bar's
    label is its OPEN time and the newest closed bar always opened before now.
    Also current: a post-boot check (bar_wait file written after down_to) that
    found no newer data than it already processed (market closed, data stalled)
    — unless that check FAILED after the boot (fetch/run failure or wrapper
    error: wait_for_bar saves the file without touching last_seen_bar, so a
    failure would otherwise read as "nothing newer").
    No bound venue → True: nothing can trade then (the reconciler idles), so
    there is no catch-up to hold back."""
    if not any(isinstance(v, dict) and v.get("pair") for v in (vens or {}).values()):
        return True
    if not os.path.isfile(os.path.join(WORKSPACE, "manager", "wait_for_bar.py")):
        return True  # no Type A/C scheduling in this workspace at all
    amounts = (cfg or {}).get("amounts") or {}
    exchanges = (cfg or {}).get("exchanges") or {}
    if not isinstance(amounts, dict) or not isinstance(exchanges, dict):
        return False
    boot = datetime(1970, 1, 1) + timedelta(seconds=float(down_to))
    epoch = datetime(1970, 1, 1)
    for name, amt in amounts.items():
        try:
            funded = bool(exchanges.get(name)) and float(amt) != 0
        except (TypeError, ValueError):
            funded = False
        td = _ac_interval(name) if funded else None
        if td is None:
            continue  # unfunded or Type B — the reconciler does not trade its signal
        need = epoch + ((boot - epoch) // td) * td - td
        if td == timedelta(days=1) and _tw_stock_daily(name, cfg):
            while need.weekday() >= 5:   # = wait_for_bar's expected bar; holidays: the file mtime
                need -= td
        path = os.path.join(WORKSPACE_STATE, "bar_wait", f"{name}.json")
        st = _read_json(path, {}) or {}
        processed = _naive_utc(st.get("last_processed_bar"))
        if processed is not None and processed >= need:
            continue
        seen = _naive_utc(st.get("last_seen_bar"))
        checked_after_boot = (_mtime(path) or 0) > down_to
        failed_after_boot = any(isinstance(st.get(k), (int, float)) and st[k] > down_to
                                for k in ("last_attempt_failed_at", "wrapper_error_alerted_at"))
        if (checked_after_boot and not failed_after_boot and processed is not None
                and seen is not None and seen <= processed):
            continue
        return False
    return True


def _ws_lib_read_only_guard():
    """The workspace lib/portfolio.py on disk carries the never-configured
    read-only guard. Only good for a reconciler that is NOT running — the next
    start loads this file."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"),
                  encoding="utf-8", errors="replace") as f:
            return "def portfolio_configured(" in f.read()
    except OSError:
        return False


def portfolio_configured(cfg_path, hb, last):
    """True = amounts were saved. False = never saved AND the code that will
    run next is the read-only one, so releasing a pause closes nothing.
    None = can't tell → the report leaves the key out, and the pages fall back
    to their old, harsher warning (web workspace.html: no key = old runtime).

    The field and the guard ship on DIFFERENT channels — this reporter with the
    runtime (automatic), lib/portfolio.py with the workspace (manual) — so
    reporting `false` off this runtime's own behaviour would tell the user
    "nothing will be closed" on every machine whose workspace is still behind
    (audit 2026-09-23 B2). Evidence per case:
      - reconciler running: only its own word counts — `read_only` in the
        snapshot it wrote (lib/portfolio._write_reconcile_snapshot). A machine
        whose update replaced the files but failed to restart (cloud-handoff U8
        `restart_failed`) still has the OLD reconcile() in memory, and that one
        flattens; a disk check would have called it read-only.
      - reconciler stopped: the file on disk is what its next start loads."""
    if os.path.exists(cfg_path) or os.path.exists(
            os.path.join(WORKSPACE, "manager", "amounts.ui.json")):
        return True
    if _fresh(hb):
        return False if isinstance(last, dict) and last.get("read_only") is True else None
    return False if _ws_lib_read_only_guard() else None


def _ws_lib_contract_override():
    """The workspace lib on disk keys a TXF-family strategy by its contracts
    override (lib/portfolio.execution_symbol) and prices the switched contract on
    paper (lib/paper_data). Bytes: see _workspace_has_signal_gate."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), "rb") as f:
            agg = b"def execution_symbol(" in f.read()
        with open(os.path.join(WORKSPACE, "lib", "paper_data.py"), "rb") as f:
            paper = b"def _txf_root(" in f.read()
        return agg and paper
    except OSError:
        return False


def reconciler_presence_stop_mark():
    from reconciler_presence import STOP_MARK_NAME  # stdlib only
    return STOP_MARK_NAME


def _reconciler_view(hb, last):
    if hb is None:
        hb = _mtime(os.path.join(WORKSPACE_STATE, "heartbeat", "reconciler"))
    if last is None:
        last = _read_json(os.path.join(WORKSPACE, "manager", "last_reconcile.json"))
    caps = last.get("caps") if isinstance(last, dict) else None
    # a stop mark newer than the last beat = confirmed stopped (reconciler_presence.heartbeat_live)
    stopped = (_mtime(os.path.join(WORKSPACE_STATE, reconciler_presence_stop_mark())) or 0) >= (hb or 0) > 0
    return _fresh(hb) and not stopped, isinstance(caps, list) and "contract_override" in caps


def _reconciler_absent():
    """reconciler_presence.absent for this process: the desktop daemon builds
    the report in-process and registered its supervisor there (LOCAL_HOST);
    the cloud timer runs this file alone and scans the process list."""
    import reconciler_presence  # same runtime dir; stdlib only (never command_listener)
    return reconciler_presence.absent(
        local=os.environ.get("BLAVE_AGENT_LOCAL") == "1", host=reconciler_presence.LOCAL_HOST,
        pids=lambda: reconciler_presence.unsupervised_reconciler_pids(all_=True))


def _tw_accounts_view():
    """(host, [account]) on a desktop running several exchange accounts with any 台指期 account among them: those
    accounts' own reconcilers answer the contract questions below (spec desktop-multi-account §4.2), not the legacy
    one's. None otherwise — the cloud and a one-account machine keep the legacy view, unchanged."""
    import reconciler_presence
    host = reconciler_presence.local_accounts_host()
    accts = host.tw_accounts() if host is not None else None
    return (host, accts) if accts else None


def _account_caps(host, account, cap, on_disk, unknown):
    """One account's answer, by the rule the three questions share: its running reconciler's caps (fresh heartbeat,
    no newer stop mark), else — provably no process for it — the lib on disk; anything else `unknown`."""
    import reconciler_presence
    hb_path, last_path, _state = host.account_files(account)
    hb = _mtime(hb_path)
    stopped = (_mtime(os.path.join(WORKSPACE_STATE, reconciler_presence_stop_mark())) or 0) >= (hb or 0) > 0
    if _fresh(hb) and not stopped:
        last = _read_json(last_path)
        caps = last.get("caps") if isinstance(last, dict) else None
        return isinstance(caps, list) and cap in caps
    try:
        absent = reconciler_presence.account_absent(host, account)
    except Exception:
        return unknown
    return on_disk() if absent else unknown


def can_switch_contract(hb=None, last=None):
    """Whether a contract switch may be saved now. An old reconciler ignores
    portfolio_config["contracts"] and trades the saved lots on the strategy's
    SYMBOL — 20 TMF read as 20 TXF. Running (fresh heartbeat): only its own word
    counts (`caps` in its snapshot, lib/portfolio.RECONCILE_CAPS). Not running:
    only when it is CERTAIN no reconciler process exists
    (reconciler_presence.absent) does the lib on disk count — the next
    start loads it, and that start is gated on it again
    (command_listener._contracts_start_block). A stale heartbeat with a process
    that may still be there (stuck in a broker call, back from sleep, an old one
    waiting on a deferred restart) is fail-closed.
    Desktop with several accounts: every 台指期 account's own reconciler must say yes."""
    tw = _tw_accounts_view()
    if tw is not None:
        return all(_account_caps(tw[0], a, "contract_override", _ws_lib_contract_override, False) for a in tw[1])
    fresh, caps = _reconciler_view(hb, last)
    if fresh:
        return caps
    try:
        absent = _reconciler_absent()
    except Exception as e:
        print(f"[portfolio_reporter] reconciler presence check failed: {type(e).__name__}: {e}",
              file=sys.stderr)
        return False
    return absent and _ws_lib_contract_override()


def _ws_lib_rollover_halt_freeze():
    """The workspace lib on disk freezes a rollover whole under HALT."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), "rb") as f:
            return b"'rollover_halted'" in f.read()
    except OSError:
        return False


def _ws_lib_halt_freeze():
    """The workspace lib on disk refuses every order under HALT (0.1.27)."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "guard.py"), "rb") as f:
            return b"def _check_halt_freeze" in f.read()
    except OSError:
        return False


def halt_freezes(hb=None, last=None):
    """Whether a HALT here sends nothing at all — closes, exits and SL/TP
    included — or, on an older lib, only refuses entries. Same evidence rule as
    can_hold_rollover_in_halt: a running reconciler's caps, else (provably no
    process) the lib on disk. Unknown (stale heartbeat, a process that may still
    be there, a failed check) = True: "exits and SL/TP still run" is the promise
    that hurts when false — the user stops watching a position nobody manages."""
    fresh, _ = _reconciler_view(hb, last)
    if last is None:
        last = _read_json(os.path.join(WORKSPACE, "manager", "last_reconcile.json"))
    if fresh:
        caps = last.get("caps") if isinstance(last, dict) else None
        return isinstance(caps, list) and "halt_freeze" in caps
    try:
        absent = _reconciler_absent()
    except Exception:
        return True
    return not absent or _ws_lib_halt_freeze()


def can_hold_rollover_in_halt(hb=None, last=None):
    """A switch saved under HALT is safe only with code that freezes the whole
    rollover while halted — older code would send the old contract's close
    (reduces pass HALT) and deny the new one's entry. Same evidence rule as
    can_switch_contract: a running reconciler's caps, else (provably no
    process) the lib on disk. Desktop with several accounts: every 台指期 account's own reconciler."""
    tw = _tw_accounts_view()
    if tw is not None:
        return all(_account_caps(tw[0], a, "rollover_halt_freeze", _ws_lib_rollover_halt_freeze, False)
                   for a in tw[1])
    fresh, _ = _reconciler_view(hb, last)
    if last is None:
        last = _read_json(os.path.join(WORKSPACE, "manager", "last_reconcile.json"))
    if fresh:
        caps = last.get("caps") if isinstance(last, dict) else None
        return isinstance(caps, list) and "rollover_halt_freeze" in caps
    try:
        absent = _reconciler_absent()
    except Exception:
        return False
    return absent and _ws_lib_rollover_halt_freeze()


def contract_override_broken(hb=None, last=None):
    """A switch already in force that the next order would ignore: a running
    reconciler without the caps, or — stopped — a lib on disk without them (what
    its next start loads). Refusing on the disk is the safe direction; it gates
    plain amounts saves of a strategy whose switch is in force."""
    if last is None:
        last = _read_json(os.path.join(WORKSPACE, "manager", "last_reconcile.json"))
    fresh, caps = _reconciler_view(hb, last)
    if fresh and isinstance(last, dict):
        return not caps   # positive evidence only: the running one's own snapshot lacks the caps
    # stopped, or running with no snapshot (an unbind clears it; a new process has not
    # written one yet): what runs next is the lib on disk
    return not _ws_lib_contract_override()


def can_preview_signal():
    """The workspace lib stops a signal_preview run before the save (lib/runner.SIGNAL_PREVIEW_ENV) and refuses
    its orders (lib/guard.refuse_in_preview): an older runner ignores the variable, runs an ordinary live tick
    and writes state.json; an older guard lets an order through. Both, or no preview."""
    lib = os.path.join(WORKSPACE, "lib")
    try:
        return b"def _write_signal_preview(" in atomic_file.read_bytes(os.path.join(lib, "runner.py")) \
            and b"def refuse_in_preview(" in atomic_file.read_bytes(os.path.join(lib, "guard.py"))
    except OSError:
        return False


def can_trade_portfolio():
    """The workspace lib trades Type C portfolios live: its runner writes the
    per-asset weights (lib/runner.typec_live_state) and its aggregation reads
    them. Both files ship on the manual channel, so the runtime asks the disk —
    a runtime that allowed funding a portfolio beside an older lib would show
    it as trading while nothing ever does."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "runner.py"), encoding="utf-8",
                  errors="replace") as f:
            runner = "def typec_live_state(" in f.read()
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), encoding="utf-8",
                  errors="replace") as f:
            agg = "Type C (lib/runner.typec_live_state)" in f.read()
        return runner and agg
    except OSError:
        return False


def can_paper_twstock():
    """The workspace lib paper-trades TW stocks: TWD money folded into the USD
    ledger, TW codes as spot inventory, the TWSE session held by the reconcile
    (lib/paper_data.tw_session_open + lib/portfolio._paper_tw_closed_keys).
    Asked of the disk like can_trade_portfolio — the pages unlock TW stock
    amounts on paper only beside a lib that books them in USD."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "paper_data.py"), encoding="utf-8",
                  errors="replace") as f:
            pd_ok = "def tw_session_open(" in f.read()
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), encoding="utf-8",
                  errors="replace") as f:
            pf_ok = "def _paper_tw_closed_keys(" in f.read()
        return pd_ok and pf_ok
    except OSError:
        return False


def _ws_lib_own_only():
    """The workspace lib/portfolio.py on disk has the own-positions-only rule
    (every config without "self_ledger": false diffs against the book)."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"),
                  encoding="utf-8", errors="replace") as f:
            return "def own_positions_only(" in f.read()
    except OSError:
        return False


def own_positions_only(cfg, hb, last):
    """Does the code that trades on this machine leave every position it did
    not open alone? The flag says so when it is written; a missing key is the
    lib's call, and the lib ships on the manual channel — so, as with
    portfolio_configured: a running reconciler's own word (`own_only` in its
    snapshot), else the lib on disk its next start loads. Reporting true off
    this runtime alone would tell a user on an old lib that their manual
    positions are safe while it closes them."""
    flag = (cfg or {}).get("self_ledger")
    if flag is not None:
        return bool(flag)
    if _fresh(hb):
        return isinstance(last, dict) and last.get("own_only") is True
    return _ws_lib_own_only()


def restart_stop(hb=None, cfg=None, vens=None):
    """Why trading is off after a machine restart, while
    state/reconciler_stopped.json exists (command_listener._machine_restart_check
    writes it, 啟動下單 removes it), else None:
      {"reason": "machine_restart", "at": last heartbeat before the reboot,
       "gated": bool, "recomputed": bool}
    `recomputed` (see _recomputed_since): every funded Type A/C strategy has
    computed on the bars that existed when the machine came back, so 補齊部位
    would trade current signals; false = at least one still holds a pre-restart
    signal (the pages grey 補齊部位 out; 等新訊號 stays available).
    `alive` stays false the whole time (every consumer reads stopped ⇒ not
    trading). `gated: false` is the one exception to "nothing goes out": a
    reconciler has beaten since the stop (the kill did not land, or something
    restarted it) and has NOT proved it honours the record (no fresh
    state/heartbeat/reconciler.gated — an old process, even with a new
    reconciler.py on disk) — it may be trading. Nothing running since the stop
    is gated: nothing can send."""
    path = os.path.join(WORKSPACE_STATE, "reconciler_stopped.json")
    if not os.path.exists(path):
        return None
    info = _read_json(path, {})
    info = info if isinstance(info, dict) else {}
    since = info.get("stopped_at", info.get("down_to"))
    beating = bool(hb and isinstance(since, (int, float)) and int(hb) > since and _fresh(hb))
    at = info.get("at")
    down_to = info.get("down_to")
    if not isinstance(down_to, (int, float)):
        # an old or hand-made record: the file is written at detection time,
        # right after the boot — its mtime is the next-best "machine came back"
        down_to = _mtime(path)
    try:  # this flag must never cost the report itself
        recomputed = (_recomputed_since(down_to, cfg, vens)
                      if isinstance(down_to, (int, float)) else False)
    except Exception as e:
        print(f"[portfolio_reporter] recomputed check failed: {type(e).__name__}: {e}",
              file=sys.stderr)
        recomputed = False
    return {"reason": "machine_restart", "at": at if isinstance(at, int) else None,
            "gated": not (beating and not _gated_marker_fresh(hb)),
            "recomputed": recomputed}


def _capital_account_paused():
    """群益's own account is paused while the machine is not (another account started alone): it has not traded."""
    root = os.path.join(WORKSPACE_STATE, "accounts")
    try:
        ids = os.listdir(root)
    except OSError:
        return False
    return any(venue_traits.venue_of(a) == venue_traits.CAPITAL and os.path.exists(os.path.join(root, a, "HALT"))
               for a in ids)


def halt_state(hb=None, last=None):
    """Kill-switch state, read the same way lib/guard.py writes it: the FILE'S
    EXISTENCE is authoritative and unreadable content still counts as halted.
    `freeze` (also when not halted, for the pause dialog) = halt_freezes()."""
    path = os.path.join(WORKSPACE_STATE, "HALT")
    try:
        freeze = halt_freezes(hb, last)
    except Exception as e:
        print(f"[portfolio_reporter] halt freeze check failed: {type(e).__name__}: {e}",
              file=sys.stderr)
        freeze = True
    import capital_connect
    if not os.path.exists(path):
        if not _capital_account_paused():
            capital_connect.book_restarted(started=True)   # a pause taken off without 啟動下單 (lib/halt_release)
        return {"halted": False, "freeze": freeze}
    info = _read_json(path, {}) or {}
    guard_state = _read_json(os.path.join(WORKSPACE_STATE, "venue_account.json"), {})
    guard_state = guard_state if isinstance(guard_state, dict) else {}
    hold, mark = guard_state.get("book_hold"), guard_state.get("bind_reset")
    mismatch = _halt_mismatch(info.get("mismatch"))
    unexplained = _halt_unexplained(info.get("unexplained"))
    return {
        "halted": True,
        "at": info.get("ts"),
        "reason": info.get("reason"),
        "source": info.get("source"),
        # 「暫停並關閉部位」: true only when a flatten really started (command_listener._mark_halt_closing);
        # absent on every other HALT and on runtimes before it
        **({"closing": info["closing"]} if isinstance(info.get("closing"), bool) else {}),
        # the press that wrote it (command_listener._close_all): close_id matches last_flatten.close_id;
        # already_halted = pressed while already paused, not a new pause
        **({"close_id": info["close_id"][:64]} if isinstance(info.get("close_id"), str) and info["close_id"] else {}),
        **({"already_halted": info["already_halted"]} if isinstance(info.get("already_halted"), bool) else {}),
        **({"mismatch": mismatch} if mismatch else {}),
        **({"unexplained": unexplained} if unexplained else {}),
        **_halt_park_mismatch(info), **_all_book_changes(),
        **_halt_read_kind(info.get("reason")),
        "blocked": _halt_denials(info.get("ts")),
        # true = no Blave order of any kind, closes and exits included: every
        # HALT on a freezing lib (`freeze`), or on an older one an account-guard
        # trip awaiting confirmation / a book hold awaiting book_account_confirm.
        # false = an older lib's plain HALT: entries refused, closes / exits still
        # go out. Orders resting on the exchange (SL/TP) fire either way — they
        # are the exchange's.
        "freeze": freeze,
        # 群益 was connected again and its book started from zero: what is on the account is the user's, and
        # strategies may open it once more after a start. Goes with 啟動下單
        **({"book_restarted": venue_traits.CAPITAL} if capital_connect.book_restarted() else {}),
        "holds_all": freeze or bool(guard_state.get("pending"))
        or bool(isinstance(mark, dict) and mark.get("venue") and not mark.get("acked"))
        or bool(isinstance(hold, dict) and hold.get("venue")),
    }


# the reconciler before 0.2.3 halted after three position reads it could not classify; it no longer
# does (spec desktop-halt-silent §4-1), but such a HALT can still be standing. Read once, here, so the
# pages key off fields: {"kind": "read", "venue": id or None}
_READ_HALT_RE = re.compile(r"^\d+ consecutive position-read errors the bot could not classify \(last: ([a-z0-9_]{1,40}|\?)[ :]")


def _halt_read_kind(reason):
    m = _READ_HALT_RE.match(reason) if isinstance(reason, str) else None
    if not m:
        return {}
    return {"kind": "read", "venue": None if m.group(1) == "?" else m.group(1)}


def _halt_num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _halt_unexplained(rows):
    """Parked orders the account did not explain while a HALT was already on (lib/guard.annotate_halt):
    [{park_id, venue, symbol, at, reason, account?}], at most 5 (account: on a machine with several). The api raises a halt P1 per new park_id."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("park_id"), str) or not r["park_id"]:
            continue
        at = _halt_num(r.get("at"))
        out.append({"park_id": r["park_id"][:80],
                    "venue": r.get("venue")[:32] if isinstance(r.get("venue"), str) else None,
                    "symbol": r.get("symbol")[:40] if isinstance(r.get("symbol"), str) else None,
                    "at": at, "reason": r.get("reason")[:200] if isinstance(r.get("reason"), str) else None,
                    **({"account": r["account"][:32]} if isinstance(r.get("account"), str) and r["account"] else {})})
    return out[-5:]


def _halt_park_mismatch(info):
    """{"park_mismatch": {park_id, venue, symbol, account?}}: the parked order the account did not explain, on the
    pause the reconciler tripped for it (manager/reconciler._park_unexplained); its words are the pause's `reason`.
    `account` = the id, on a machine with several. One found while already paused is in `unexplained` instead."""
    m = info.get("park_mismatch") if isinstance(info, dict) else None
    if not isinstance(m, dict) or not isinstance(m.get("venue"), str) or not m["venue"]:
        return {}
    cut = lambda k, n: m[k][:n] if isinstance(m.get(k), str) and m[k] else None
    return {"park_mismatch": {"park_id": cut("park_id", 80), "venue": cut("venue", 32), "symbol": cut("symbol", 40),
                              **({"account": cut("account", 32)} if cut("account", 32) else {})}}


def _all_book_changes():
    """The machine's pause stands over every account: the changes of each (`account` = the added one's id)."""
    base = os.path.join(WORKSPACE_STATE, "accounts")
    try:
        added = sorted(a for a in os.listdir(base) if os.path.exists(os.path.join(base, a, "hand_close.json")))
    except OSError:
        added = []
    out = _book_changes_of(WORKSPACE_STATE).get("book_changes", [])
    for a in added:
        out += _book_changes_of(os.path.join(base, a), a).get("book_changes", [])
    return {"book_changes": out[:20]} if out else {}


def _book_changes_of(state_dir, account=None):
    """{"book_changes": [{venue, symbol, side, from, to, unit, at, why, account?}]}: what trading paused took off the
    book by the account's own numbers, no order having reported it (lib/portfolio.note_book_change), for the start
    dialog. from / to: "lots" or "base" units. why: closed_by_hand | close_seen | entry_seen (an entry
    booked by the account: the record grew). Absent when there is none."""
    doc = _read_json(os.path.join(state_dir, "hand_close.json"), {})
    out = []
    for r in (doc.get("changes") if isinstance(doc, dict) and isinstance(doc.get("changes"), list) else [])[-20:]:
        if not isinstance(r, dict) or not all(isinstance(r.get(k), str) and r[k] for k in ("venue", "symbol")):
            continue
        a, b = _halt_num(r.get("from")), _halt_num(r.get("to"))
        if a is None or b is None or r.get("side") not in ("long", "short"):
            continue
        out.append({"venue": r["venue"].split("__")[0][:32], "symbol": r["symbol"][:40], "side": r["side"], "from": a, "to": b,
                    "unit": "lots" if r.get("unit") == "lots" else "base", "at": _halt_num(r.get("at")),
                    "why": r["why"][:32] if isinstance(r.get("why"), str) else None, **({"account": account} if account else {})})
    return {"book_changes": out} if out else {}


def _halt_mismatch(m):
    """The legs a Bitget account switch did not carry over (lib/account_bitget writes them on
    its HALT): {kind, venue, mode, legs: [{symbol, side, before, now}]} — before / now are
    quantities, None = no such leg. Anything else is dropped, never passed on as is."""
    if not isinstance(m, dict) or m.get("kind") != "bitget_mode_mismatch":
        return None
    legs = []
    for r in m.get("legs") if isinstance(m.get("legs"), list) else []:
        if isinstance(r, dict) and isinstance(r.get("symbol"), str) and r.get("side") in ("long", "short"):
            before, now = _halt_num(r.get("before")), _halt_num(r.get("now"))
            if before is not None or now is not None:
                legs.append({"symbol": r["symbol"][:40], "side": r["side"], "before": before, "now": now})
    if not legs:
        return None
    return {"kind": m["kind"], "venue": "bitget", "mode": m.get("mode") if m.get("mode") in ("uta", "classic") else None,
            "legs": legs[:20]}


def account_guard(state_dir=None):
    """The reconciler's account guard (blave-agent manager/reconciler.py):
    whether an exchange account id is seeded, whether a confirmation is
    pending, and why the last id read failed. That read is fail-soft — a
    permission-scoped key just skips the check — so without this a machine
    that never seeds its id looks the same as one that is protected. Never
    the id itself. None = a reconciler that predates the guard. `state_dir` = one account's state
    folder (trade_accounts); default the original account's."""
    state_dir = state_dir or WORKSPACE_STATE
    stored = _read_json(os.path.join(state_dir, "venue_account.json"))
    read = _read_json(os.path.join(state_dir, "account_id_read.json"))
    stored = stored if isinstance(stored, dict) else None
    read = read if isinstance(read, dict) else None
    if stored is None and read is None:
        return None
    stored, read = stored or {}, read or {}
    venue = read.get("venue") or stored.get("venue")
    error = read.get("error") if read.get("venue") == venue else None
    return {
        "venue": venue,
        "account_id_seeded": bool(stored.get("account_id")) and stored.get("venue") == venue,
        # False = this venue's account lib cannot read an id (only the empty-read
        # check guards it); None = not recorded yet
        "account_id_supported": read.get("supported") if read.get("venue") == venue else None,
        "last_read_error": str(error)[:120] if error else None,
        "last_read_at": read.get("at"),
        "pending": bool(stored.get("pending")),
        # a key change the machine could not match to the account Blave's
        # positions there are on: nothing trades on that venue until the user
        # answers `book_account_confirm {venue, same}` (or the id reads). Only
        # a question worth asking — a network hiccup holds silently.
        "book_hold": _book_hold(stored.get("book_hold")),
    }


def _book_hold(hold):
    if not isinstance(hold, dict) or not hold.get("ask") or not hold.get("venue"):
        return None
    return {"venue": str(hold["venue"]), "reason": str(hold.get("reason") or "")[:300],
            "since": hold.get("since")}


# = manager/reconciler UNREACHABLE_EVENT_AFTER_S / OUTAGE_STALE_S
READ_OUTAGE_LONG_S = 1800
READ_OUTAGE_STALE_S = 3600


def read_outage(state_dir=None, now=None):
    """The reconciler's position reads failing without a HALT (blave-agent manager/reconciler.py
    _on_read_failure, state/reconciler_outage.json; a good read deletes the file): {since, last,
    venue, kind, minutes, long}, None = reads are fine, or the record is older than the
    reconciler itself keeps (its process is gone). kind = the latest failure's class, "transient"
    or "unknown". long = failing READ_OUTAGE_LONG_S or more: nothing has traded since `since` and
    the reconciler keeps retrying — the pages must not say 執行中 (Wei 2026-12-15). Also true under
    a HALT: the HALT reads first. `state_dir` as in account_guard."""
    now = time.time() if now is None else now
    doc = _read_json(os.path.join(state_dir or WORKSPACE_STATE, "reconciler_outage.json"))
    if not isinstance(doc, dict):
        return None
    try:
        since = float(doc["since"])
        last = float(doc.get("last") or since)
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(since) and math.isfinite(last)) or now - last > READ_OUTAGE_STALE_S:
        return None
    venue = doc.get("venue")
    return {"since": int(since), "last": int(last),
            "venue": venue[:32] if isinstance(venue, str) else None,
            "kind": "unknown" if doc.get("kind") == "unknown" else "transient",
            "minutes": max(0, int((now - since) // 60)),
            "long": now - since >= READ_OUTAGE_LONG_S}


# ── several exchange accounts (spec multi-account-per-host v3 §8, §9a) ───────────────────────────────
# Read as JSON and file names only, like the rest of this reporter: the workspace's lib/accounts.py is not
# imported. The top-level fields stay the machine's (state/HALT) and the original account's; each
# account's own pause, guard, heartbeat and exchange read are under `trade_accounts`.
_SCOPED_ACCOUNT_RE = re.compile(r"^([a-z0-9]{2,20})__a[0-9]{1,3}$")
_ACCOUNT_ID_RE = re.compile(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$")
IDENTITY_HASH_LEN = 12


def _account_state(account_id):
    """An account's state/ folder: an added one's own; the original one's is state/ (its pause excepted)."""
    m = _SCOPED_ACCOUNT_RE.match(account_id)
    return os.path.join(WORKSPACE_STATE, "accounts", account_id) if m else WORKSPACE_STATE


def _listed_accounts():
    doc = _read_json(os.path.join(WORKSPACE, "manager", "accounts.json"))
    rows = doc.get("accounts") if isinstance(doc, dict) else None
    return {a: r for a, r in (rows or {}).items() if isinstance(rows, dict) and isinstance(r, dict)
            and isinstance(a, str) and _ACCOUNT_ID_RE.match(a)}


def _key_owner(vid, listed):
    """The account a key pair found in .env as `vid` belongs to, None = nobody's. A TW broker keeps its fixed key
    names whichever account owns them (sinopac_api_key): the one accounts.json lists for it, the newest when an
    unbound one lingers, else the bare id; a hand-written SINOPAC__A3_* pair is no account's.
    = lib/accounts.owner_of and command_listener._account_rows (tests/check_tw_owner_bound.py holds the three equal)."""
    if not venue_traits.has(venue_traits.venue_of(vid), "hand_wired"):
        return vid
    if _SCOPED_ACCOUNT_RE.match(vid):
        return None
    ids = [a for a in listed if venue_traits.venue_of(a) == vid]
    return max(ids, key=lambda a: int(a.rsplit("__a", 1)[1]) if "__a" in a else 1) if ids else vid


def account_ids(vens):
    """{id: bound} on a machine with several exchange accounts — an added account's key in .env, or two
    listed; None on a machine with one."""
    listed = _listed_accounts()
    asleep = venue_traits.dormant(WORKSPACE)   # its left-over bare keys are nobody's account (lib/accounts.asleep)
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":   # = command_listener._setting_up
        asleep -= {m.VENUE for m in (sinopac_service, fubon_service) if m.VENUE in listed and m.bound(WORKSPACE) is True}
    keyed = set()
    for v, row in (vens or {}).items():
        a = _key_owner(v, listed) if row.get("pair") and _ACCOUNT_ID_RE.match(v) else None
        if a and (_SCOPED_ACCOUNT_RE.match(a) or (row.get("order") and a not in asleep)):
            keyed.add(a)
    if not any(_SCOPED_ACCOUNT_RE.match(v) for v in keyed) and len(listed) < 2:
        return None
    return {a: a in keyed for a in sorted(set(listed) | keyed)}


# The key identity_hash is keyed with (Wei 12-09): random, one per machine, made the first time an added
# account is reported and never sent. A bare hash of a uid of 8–10 digits is reversed by trying them all;
# keyed, the hash only says "same exchange account as before" on this machine. A new key changes every
# hash, and the platform then restarts each account's curve — so a key that is there but cannot be read
# right now skips the hash for that report, and only a missing file makes a new key.
IDENTITY_KEY_PATH = os.path.join(WORKSPACE_STATE, "identity_key")
_IDENTITY_KEY_RE = re.compile(r"^[0-9a-f]{64}$")


def _link_new(tmp, path):
    """atomic_file.replacing's last step for a file made once: a key another reporter made first stays."""
    try:
        os.link(tmp, path)
    except FileExistsError:
        pass
    finally:
        os.remove(tmp)


def identity_key(_made=False):
    """This machine's key (bytes), made on first use; None when it is there but unreadable or malformed,
    or cannot be made (read once more after making it, never again)."""
    try:
        text = atomic_file.read_bytes(IDENTITY_KEY_PATH).decode("ascii", "replace").strip()
    except FileNotFoundError:
        if _made:   # made (or another reporter did) and still not readable — a dangling link, say
            print("[portfolio_reporter] identity key missing right after making it — no identity_hash this time",
                  file=sys.stderr)
            return None
        os.makedirs(WORKSPACE_STATE, exist_ok=True)
        with atomic_file.replacing(IDENTITY_KEY_PATH, perm=0o600, replace=_link_new) as f:
            f.write(secrets.token_hex(32))
            f.flush()
            os.fsync(f.fileno())
        return identity_key(_made=True)
    except OSError as e:
        print(f"[portfolio_reporter] identity key unreadable ({type(e).__name__}) — no identity_hash this time",
              file=sys.stderr)
        return None
    if not _IDENTITY_KEY_RE.match(text):
        print("[portfolio_reporter] identity key malformed — no identity_hash, the key is not replaced",
              file=sys.stderr)
        return None
    return bytes.fromhex(text)


def identity_hash(uid, key):
    """The exchange account's uid as the platform may see it: an HMAC-SHA256 prefix under this machine's
    key, never the uid. A different hash under the same account id = another exchange account (the
    curve restarts, §9a). None without a uid or a key."""
    if uid is None or str(uid) == "" or not key:
        return None
    return hmac.new(key, str(uid).encode(), hashlib.sha256).hexdigest()[:IDENTITY_HASH_LEN]


def _account_halt(account_id, freeze):
    """One account's own pause (state/accounts/<id>/HALT). `freeze` = the machine's halt_freezes(): one
    lib runs every account. On a desktop running several, that account's own reconciler answers (spec
    desktop-multi-account §4.2: per account; the top level stays the legacy one's)."""
    import reconciler_presence
    host = reconciler_presence.local_accounts_host()
    if host is not None:
        freeze = _account_caps(host, account_id, "halt_freeze", lambda: _ws_lib_halt_freeze(), None)
        freeze = True if freeze is None else freeze   # unknown = True, as halt_freezes()
    path = os.path.join(WORKSPACE_STATE, "accounts", account_id, "HALT")
    if not os.path.exists(path):
        return {"halted": False, "freeze": freeze}
    info = _read_json(path, {}) or {}
    info = info if isinstance(info, dict) else {}
    unexplained = _halt_unexplained(info.get("unexplained"))   # found while this account was already paused
    # the user paused it: the machine's 啟動下單 leaves it on (= command_listener._user_paused: the
    # account_added mark of an account not started since it was added is not the user's, that start lifts it)
    upath = os.path.join(WORKSPACE_STATE, "accounts", account_id, "USER_PAUSE")
    mark = _read_json(upath)
    user = os.path.exists(upath) and not (isinstance(mark, dict) and mark.get("source") == "account_added")
    return {"halted": True, "freeze": freeze, "at": info.get("ts"),
            "user_paused": user,
            # = user_paused, the name the web reads (pfAcctState: h.user)
            "user": user,
            "reason": str(info["reason"])[:300] if isinstance(info.get("reason"), str) else None,
            "source": str(info["source"])[:64] if isinstance(info.get("source"), str) else None,
            # the machine's pause it takes over had its notice (command_listener._pause_dead_wallets): no second one
            **({"told": True} if info.get("told") is True else {}),
            **({"unexplained": unexplained} if unexplained else {}), **_halt_park_mismatch(info),
            **_book_changes_of(_account_state(account_id), account_id)}


def _account_read(account_id, acct_json):
    """The account reader's entry for it (runtime/account_reader: `venues` by account id), the fields
    the pages draw."""
    doc = acct_json if isinstance(acct_json, dict) else {}
    rows = doc.get("venues")
    e = rows.get(account_id) if isinstance(rows, dict) else None
    if not isinstance(e, dict):
        return None
    err = e.get("error")
    return {"ok": bool(e.get("ok")), "equity": e.get("equity"), "currency": e.get("currency"),
            "positions": e.get("positions"), "read_at": doc.get("read_at"),
            "error": err if isinstance(err, dict) else None,
            # why a read is not there yet (account_reader._waiting) and whether one ever passed: the pages tell
            # 「等開盤」/「連接中…」 from a failed connection by them. None = the read did not say
            "waiting": e.get("waiting"), "retry_at": e.get("retry_at"), "ever_ok": e.get("ever_ok")}


def _missing_accounts():
    """The ids state/accounts_runtime_missing names: the watchdog starts no reconciler for them."""
    doc = _read_json(ACCOUNTS_MISSING_PATH)
    ids = doc.get("accounts") if isinstance(doc, dict) else None
    return {a for a in ids if isinstance(a, str)} if isinstance(ids, list) else set()


def _starting(a, bound, row, life, halt, lives, missing, machine_halted, stopped):
    """An account whose reconciler has never beaten (heartbeat_at null), bound, not paused (nor the machine), the
    machine not stopped, not one the watchdog skips (accounts_runtime_missing), added less than HEARTBEAT_STALE_S
    ago with another account's reconciler beating (the watchdog runs and starts it). A started reconciler writes
    its progress mark right after the lock (last_sign_of_life counts it): heartbeat_at is set from then on."""
    if life is not None or not bound or halt.get("halted") or machine_halted or stopped is not None or a in missing:
        return False
    if not any(_fresh(t) for b, t in lives.items() if b != a):
        return False
    try:
        added = datetime.fromisoformat(str(row.get("created_at"))).timestamp()
    except (TypeError, ValueError):
        return False
    return 0 <= time.time() - added < HEARTBEAT_STALE_S


def account_names(ids, listed):
    """{id: the name accounts.json has, else the default: the exchange's, `OKX 2` when an account here has it, then
    the lowest free number} — two accounts never report the same name. = lib/accounts.accounts()'s names."""
    names = {a: r["name"][:20] for a in ids for r in [listed.get(a) or {}] if isinstance(r.get("name"), str) and r["name"]}
    taken = {n.casefold() for n in names.values()}
    for a in sorted(ids, key=lambda a: (int(a.rsplit("__a", 1)[1]) if "__a" in a else 1, a)):
        if a in names:
            continue
        n = 1
        name = label = (venue_traits.get(venue_traits.venue_of(a), "account_name")
                        or venue_traits.get(venue_traits.venue_of(a), "label") or venue_traits.venue_of(a))
        while name.casefold() in taken:
            n += 1
            name = f"{label} {n}"
        names[a] = name[:20]
        taken.add(name.casefold())
    return names


def trade_accounts(vens, freeze=True, cfg=None, machine_halted=False, stopped=None):
    """[{id, venue, name, kind, bound, halt, heartbeat_at, alive, starting, account, account_guard, identity_hash,
    last_flatten}] on a machine with several exchange accounts; None on a machine with one.
    machine_halted / stopped: the report's halt.halted and reconciler.stopped (both only feed `starting`)."""
    ids = account_ids(vens)
    if ids is None:
        return None
    listed = _listed_accounts()
    acct_json = _read_json(os.path.join(WORKSPACE, "manager", "account.json"))
    seed = _read_json(os.path.join(WORKSPACE, "manager", "ledger_seed.json"))
    books = seed.get("venue_account") if isinstance(seed, dict) else None
    books = books if isinstance(books, dict) else {}
    key = None
    if any(isinstance(b, dict) and b.get("id") not in (None, "") for b in books.values()):
        try:   # a 12-character hash never costs the whole report (full disk, read-only state/, no hard links)
            key = identity_key()
        except Exception as e:
            print(f"[portfolio_reporter] identity key not made ({type(e).__name__}) — no identity_hash this time",
                  file=sys.stderr)
    out = []
    lives = {a: last_sign_of_life(_account_state(a)) for a in ids}
    names = account_names(ids, listed)
    missing = _missing_accounts()
    for a, bound in ids.items():
        row = listed.get(a) or {}
        venue = venue_traits.venue_of(a)
        st = _account_state(a)
        life = lives[a]
        book = books.get(a) if isinstance(books.get(a), dict) else {}
        halt = _account_halt(a, freeze)
        out.append({
            "id": a, "venue": venue,
            "name": names[a],
            "kind": row.get("kind") if row.get("kind") in ("normal", "lead") else "normal",
            "bound": bound,
            "halt": halt,
            # null until its reconciler's first beat
            "heartbeat_at": life,
            "alive": _fresh(life),
            # never beaten yet (heartbeat_at null) and just added: the watchdog starts it in seconds. False past
            # HEARTBEAT_STALE_S from the add — then a null heartbeat_at is a beat that never came
            "starting": _starting(a, bound, row, life, halt, lives, missing, machine_halted, stopped),
            "account": _account_read(a, acct_json),
            "account_guard": account_guard(st),
            "outage": read_outage(st),
            "identity_hash": identity_hash(book.get("id"), key),
            # this account's own close (close_all {account}, an unbind): flatten --account writes it here
            "last_flatten": _small_json(os.path.join(WORKSPACE_STATE, "accounts", a, "last_flatten.json")),
            # its reconciler's snapshot (manager/accounts/<id>/ for an added one); None = not read yet
            "last_reconcile": last_reconcile(a),
            # the top-level fields of the same names, this account's own (the top-level ones are the original
            # account's): its close-then-unbind, its orders of unknown outcome, its deferred paper closes
            # (paper is only ever the original account: [] for an added one). signals_frozen is the
            # machine's (the scheduler freezes every signal at once), repeated so each account reads whole
            "unbind_after_close": unbind_after_close_view(a),
            "order_unconfirmed": _order_unconfirmed(st),
            "deferred_close": deferred_close(st),
            "signals_frozen": signals_frozen(cfg),
        })
    return out


def p(rel, account_id):
    """= lib/accounts.p(rel, id): an added account's copy under state|manager/accounts/<id>/ (the reporter
    imports no workspace code)."""
    if not _SCOPED_ACCOUNT_RE.match(account_id):
        return rel
    head, _, rest = rel.partition("/")
    return os.path.join(head, "accounts", account_id, rest)


_UNCONFIRMED_MAX = 20
_SENDING_S = 60   # a close going out right now (lib/unconfirmed `sending`): unknown only once it should have an answer


def _order_unconfirmed(state_dir):
    """The account's orders of unknown outcome (lib/unconfirmed: state/order_unconfirmed.json), newest
    last: [{park_id, key, venue_symbol, parked_at, manual}]; [] none; None unreadable."""
    path = os.path.join(state_dir, "order_unconfirmed.json")
    if not os.path.exists(path):
        return []
    rows = _small_json(path)
    if rows is None:
        return None
    out = [{"park_id": str(pid)[:80], "key": e.get("key"), "venue_symbol": e.get("venue_symbol"),
            "parked_at": e.get("parked_at"), "manual": bool(e.get("manual"))}
           for pid, e in rows.items() if isinstance(e, dict)
           and not (e.get("sending") and time.time() - float(e.get("parked_at") or 0) < _SENDING_S)]
    out.sort(key=lambda r: r["parked_at"] if isinstance(r["parked_at"], (int, float)) else 0)
    return out[-_UNCONFIRMED_MAX:]


def _stamp_accounts(rows):
    """Rows of orders.jsonl / order_errors.json on a machine with several accounts: each carries
    `account` — an added account's process writes it; a row without one is the original account's (its
    venue is its id, spec §3.4)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and not r.get("account"):
            v = r.get("exchange") or r.get("venue")
            if isinstance(v, str) and _ACCOUNT_ID_RE.match(v):
                r = dict(r, account=v)
        out.append(r)
    return out


# Added accounts nobody trades (spec multi-account-per-host v3 §4.2, §9): the watchdog (no runtime
# handshake: reason "runtime"; an account a hand edit of .env added: "venue") or a reconciler started
# for no account (reason "unset") writes the
# marker while it lasts; it goes out once as the accounts_runtime_missing machine event (P1), again only
# when it clears and comes back or names other accounts.
ACCOUNTS_MISSING_PATH = os.path.join(WORKSPACE_STATE, "accounts_runtime_missing")
ACCOUNTS_MISSING_SENT = os.path.join(WORKSPACE_STATE, "accounts_runtime_missing.sent")
_ACCOUNTS_MISSING_MAX = 20
_SENT_LOCK_STALE_S = 60


def accounts_runtime_missing():
    """Send the marker as an event when it is new; True when sent this call."""
    if not os.path.exists(ACCOUNTS_MISSING_PATH):
        try:
            os.remove(ACCOUNTS_MISSING_SENT)
        except OSError:
            pass
        return False
    doc = _read_json(ACCOUNTS_MISSING_PATH)
    if not isinstance(doc, dict) and os.path.exists(ACCOUNTS_MISSING_SENT):
        return False   # caught mid-write, or garbled: what was sent stands
    # an empty marker = an older watchdog's (no handshake); {"at"} only = an older reconciler's (exit 78)
    reason = doc.get("reason") if isinstance(doc, dict) else "runtime"
    # venue: the watchdog runs no reconciler for an account a hand edit of .env added (coexist spec Q5)
    reason = reason if reason in ("runtime", "unset", "venue") else "unset"
    ids = doc.get("accounts") if isinstance(doc, dict) else None
    ids = sorted({a for a in ids if isinstance(a, str) and _ACCOUNT_ID_RE.match(a)}) if isinstance(ids, list) else []
    payload = {"reason": reason, "accounts": ids[:_ACCOUNTS_MISSING_MAX]}
    key = json.dumps(payload, sort_keys=True)
    lock = ACCOUNTS_MISSING_SENT + ".lock"
    try:   # the timer and both bridges report: one of them sends
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(lock) > _SENT_LOCK_STALE_S:
                os.remove(lock)
        except OSError:
            pass
        return False
    os.close(fd)
    try:
        try:
            if atomic_file.read_bytes(ACCOUNTS_MISSING_SENT).decode("utf-8", "replace") == key:
                return False
        except OSError:
            pass
        if events.append("accounts_runtime_missing", payload) is None:
            return False
        with atomic_file.replacing(ACCOUNTS_MISSING_SENT, encoding="utf-8") as f:
            f.write(key)
        return True
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


def funded(cfg):
    """Members with money on any account, when the amounts are split across accounts (`allocations`):
    `amounts` alone is the original account's share and reads 0 for a strategy only another account
    trades (§3.5). None without `allocations` — `amounts` > 0 says it, as before."""
    mirror = _read_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
    valid = (isinstance(mirror, dict) and isinstance(mirror.get("amounts"), dict)
             and isinstance(mirror.get("exchanges"), dict))   # the mirror lib.portfolio takes (accounts.mirror_valid)
    src = mirror if valid else cfg
    if not isinstance(src, dict):
        return None
    allocations = src.get("allocations")
    if not isinstance(allocations, dict) or not allocations:
        return None
    amounts = src.get("amounts") if isinstance(src.get("amounts"), dict) else {}
    out = []
    for name in sorted(amounts):
        row = allocations.get(name) if isinstance(allocations.get(name), dict) else {}
        cells = [amounts.get(name)] + [v for a, v in row.items() if _SCOPED_ACCOUNT_RE.match(str(a))]
        total = 0.0
        for v in cells:
            try:
                total += float(v or 0)
            except (TypeError, ValueError):
                pass
        if total > 0:
            out.append(name)
    return out


def _halt_denials(since_ts):
    """How many orders the halt has refused since it was tripped.

    state/audit.jsonl is append-only and fsynced per line (lib/guard.py), so a
    tail is enough — the file can grow, and the whole point is a recent count.
    """
    path = os.path.join(WORKSPACE_STATE, "audit.jsonl")
    try:
        with open(path) as f:
            lines = f.readlines()[-500:]
    except OSError:
        return None
    n = 0
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        # Event name comes from lib/order_*.py, which is what actually refuses
        # the order — guard.py only writes halt_tripped / halt_cleared. With a
        # machine-restart record the lib refuses first (order_denied_restart);
        # its entries are ones the halt would have refused too, so they count.
        ev = row.get("event")
        if not (ev == "order_denied_halt"
                or (ev == "order_denied_restart" and row.get("intent") == "entry")):
            continue
        # ISO-8601 UTC on both sides, so string comparison is chronological.
        if not since_ts or str(row.get("ts", "")) >= str(since_ts):
            n += 1
    return n


# ── 策略管理(工作頁 投資組合 › 策略管理)──────────────────────────────────────
# Read side of command_listener's manage_* commands. Every piece is guarded on
# its own: a torn stats.json or a syntax error in a user's allocator must cost
# that one entry, never the report. `can_manage` keys on the workspace scripts
# themselves (see _workspace_manages) — this runtime updates itself from S3 but
# manager/*.py rides blave-agent's manual channel, so a new runtime on an
# old workspace is the normal state, not an edge case.

# The walk-forward's own per-day return series: the page charts managed_cum
# (the cumulative form of the same numbers) and random_benchmark.band, so this
# one only adds bytes. weights_history stays — the page's weight pane draws it.
_MGMT_STATS_DROP = ("managed_returns",)
# Ceiling on weights_history (members x OOS days). stats.json is a file the
# agent can rewrite, and _mgmt_backtest_result is a passthrough — the whole
# report rides one POST with a 4MB hard cap (openclaw/agent_strategies.py
# PORTFOLIO_MAX_BYTES), and a 413 there is TERMINAL: report() raises, main()
# exits 1, and the next timer tick re-sends the identical payload forever
# while the user's whole portfolio view sits on a stale cache. 64 members
# (command_listener._MANAGE_MAX_MEMBERS) x 3000 days at the script's own 4dp
# is ~1.3MB; the same shape with full float repr is ~3.8MB and blows the cap
# on this field alone. So bound it HERE rather than trusting the producer to
# keep rounding. Dropping the field costs nothing: the page's mgWeightSeries
# returns null on a missing/short array and simply omits the pane.
_MGMT_WEIGHTS_MAX_POINTS = 64 * 4000
_ALLOCATOR_CONSTS = ("DISPLAY_NAME", "DESCRIPTION", "PARAMS")
# manager.py's own declarations, read as literals (never imported).
_BUILTIN_CONSTS = ("BUILTIN_METHODS", "DEFAULT_METHOD")
# Mirrors blave-agent lib/allocator.py RESERVED_PARAM_KEYS: target_vol is
# the portfolio's leverage target, set once for the account and never a
# weighting input, so load() refuses a file that declares it. That guard lives
# in an import this process never does — without the same check here the picker
# would show the field and the run would die on selection.
# `lookback` is deliberately NOT in this tuple: a method that fits on a window
# owns that window and declares it like any other knob (built-in slope does),
# and the page offers it. Only a method that declares it gets to receive one.
_RESERVED_PARAM_KEYS = ("target_vol",)
# {path: (mtime_ns, size, entry|None)} — a stats.json can be several MB (trades +
# candles) and this runs every report; only a changed file is parsed again. A copy sits
# in the runtime's state dir: the timer, the .path unit and account_reader's kick each
# start a new process, and without it each one parsed every stats.json. Two reports
# writing it at once lose one side's new entries, which are then parsed once more.
_STRATEGY_FIGURES_CACHE = {}
_figures_cache_loaded = False


def _figures_cache_path():
    import strategy_reporter
    return os.path.join(strategy_reporter.STATE_DIR, "portfolio_figures.json")


def _load_figures_cache():
    """The state dir's copy into _STRATEGY_FIGURES_CACHE, once per process. A bad file or
    entry is skipped: it only costs a parse."""
    global _figures_cache_loaded
    if _figures_cache_loaded:
        return
    _figures_cache_loaded = True
    import strategy_reporter
    for path, v in strategy_reporter._load_state_file(_figures_cache_path()).items():
        if isinstance(v, list) and len(v) == 3 and type(v[0]) is int and type(v[1]) is int \
                and (v[2] is None or isinstance(v[2], dict)):
            _STRATEGY_FIGURES_CACHE.setdefault(path, tuple(v))


def _strategy_figures(name, path):
    """One strategy's picker figures, None when the file isn't a backtest
    (same membership rule as lib/pnl.load_all_stats: non-empty
    daily_returns). Annualised return/vol are not in stats.json, so they are
    computed from the daily series (sample std, matching pandas' default)."""
    data = _read_json(path)
    if not isinstance(data, dict) or not data.get("daily_returns"):
        return None
    try:
        rets = [float(v) for v in data["daily_returns"]]
        dates = data.get("daily_dates") or []
        ann_ret = statistics.fmean(rets) * 365 * 100 if rets else None
        ann_vol = statistics.stdev(rets) * 365 ** 0.5 * 100 if len(rets) > 1 else None
        return {
            "name": name,
            "days": len(dates) if dates else len(rets),
            "first_date": dates[0] if dates else None,
            "last_date": dates[-1] if dates else None,
            "ann_return_pct": None if ann_ret is None else round(ann_ret, 2),
            "ann_vol_pct": None if ann_vol is None else round(ann_vol, 2),
            "sharpe": _num(data.get("Sharpe Ratio")),
            "mdd_pct": _num(data.get("Max Drawdown [%]")),
        }
    except (TypeError, ValueError, IndexError):
        return None


def _manager_strategies():
    root = os.path.join(WORKSPACE, "strategies")
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return []
    _load_figures_cache()
    out = []
    seen = set()
    changed = False
    for name in entries:
        path = os.path.join(root, name, "stats.json")
        try:
            st = os.stat(path)
        except OSError:
            continue
        seen.add(path)
        cached = _STRATEGY_FIGURES_CACHE.get(path)
        if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            entry = cached[2]
        else:
            entry = _strategy_figures(name, path)
            _STRATEGY_FIGURES_CACHE[path] = (st.st_mtime_ns, st.st_size, entry)
            changed = True
        if entry:
            row = dict(entry)
            # 績效上次更新時刻 = stats.json 的 mtime(回測、還原的重跑、更新績效
            # 都寫它;live tick 不寫)。頁面拿它判斷「要不要先更新績效」:24h 內
            # 更新過就不標落後(連假免疫);從 st 取、不進 cache entry,cache hit
            # 時也永遠是當前值。
            row["ran_at"] = int(st.st_mtime)
            out.append(row)
    for path in list(_STRATEGY_FIGURES_CACHE):
        if path not in seen:
            _STRATEGY_FIGURES_CACHE.pop(path, None)  # deleted strategy; pop: concurrent reports
            changed = True
    if changed:
        import strategy_reporter
        strategy_reporter._save_state_file(
            _figures_cache_path(), {p: list(v) for p, v in dict(_STRATEGY_FIGURES_CACHE).items()})
    return out


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 4) if f == f else None


def _module_literals(path, names):
    """Module-level `name = <literal>` assignments from a workspace .py, via
    ast — the file is never imported (it is user/agent-editable code, and this
    process must not run any of it). Absent file, syntax error or a value that
    isn't a literal simply doesn't appear in the result. Shared by the
    allocator picker and the built-in method read, which want the same thing
    off two different files.

    None when the file can't be read or parsed at all — distinct from {},
    which means it parsed and declared none of `names`: the allocator picker
    skips an unreadable file but still lists one that simply declares nothing.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError, MemoryError, RecursionError):
        # same tuple as the literal_eval below: deeply nested source can take
        # the parse out too, and workspace_builtin_methods runs OUTSIDE
        # manager_view's per-key guard — an escape from here would cost the
        # whole report, i.e. the machine reads as dead on the web
        return None
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in names:
            continue
        try:
            out[target.id] = ast.literal_eval(node.value)
        except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
            continue
    return out


def _json_safe_params(params):
    """A declared PARAMS dict as the report may carry it: a literal set / bytes
    / tuple key would sink the whole payload at json.dumps time."""
    if not isinstance(params, dict):
        return {}
    try:
        json.dumps(params)
    except (TypeError, ValueError):
        return {}
    return params


_NOTICE_STATE = os.path.join(WORKSPACE_STATE, "reporter_notices.json")
_NOTICE_EVERY_S = 86400
_NOTICE_KEEP_S = 7 * _NOTICE_EVERY_S


def _notice_daily(key, msg):
    """Say `msg` at most once a day per `key`.

    An in-process guard would do nothing here: main() is a fresh process every
    two minutes (jobs.json), so a per-round print is ~720 identical lines a day
    in journald for one misnamed directory. A state file is the only place a
    "last said at" survives the process.

    Best-effort both ways — an unreadable state file prints (a repeat beats
    silence), a failed write may repeat next round; neither may cost the
    report. Entries older than a week are dropped so the file can't grow with
    names that no longer exist.

    stderr is the wrong audience — the only person who can act on this is the
    USER, and they never see journald. The wording is written for them anyway:
    the real fix is a report field the page renders, and this is the text it
    should carry.
    """
    now = time.time()
    seen = _read_json(_NOTICE_STATE, {})
    if not isinstance(seen, dict):
        seen = {}
    last = seen.get(key)
    if isinstance(last, (int, float)) and 0 <= now - last < _NOTICE_EVERY_S:
        return
    print(f"[portfolio_reporter] {msg}", file=sys.stderr)
    seen[key] = int(now)
    seen = {k: v for k, v in seen.items()
            if isinstance(v, (int, float)) and now - v < _NOTICE_KEEP_S}
    try:
        os.makedirs(os.path.dirname(_NOTICE_STATE), exist_ok=True)
        # random temp name: the timer, web_bridge and telegram_bridge can all build a report at once
        with atomic_file.replacing(_NOTICE_STATE) as f:
            json.dump(seen, f)
    except OSError:
        pass


def _uses_window(path):
    """allocate() refers to its second argument somewhere in its body — the
    syntactic tell for "this method looks at history". Mirrors
    lib/allocator.uses_window; pure ast, the file is never imported."""
    try:
        with open(path, "rb") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError, MemoryError, RecursionError):
        return False
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "allocate":
            params = [a.arg for a in node.args.posonlyargs + node.args.args]
            if len(params) < 2:
                return False
            window = params[1]
            return any(isinstance(n, ast.Name) and n.id == window
                       for n in ast.walk(node) if n is not node)
    return False


def _allocators():
    """allocators/<name>/allocator.py consts via ast — the file is user code
    and is never imported here. A dir whose file is missing or doesn't parse
    is skipped; a const that isn't a literal (or is absent) falls back —
    DISPLAY_NAME to the dir name, DESCRIPTION to "", PARAMS to {}.
    Two skips beyond that, both for the same reason — an entry the machine
    would refuse to run must not be offered:
      * a dir named after one of THIS workspace's built-in methods, which
        lib/allocator.load refuses to load (it would also show a second
        「等權」 in the picker). Only on a workspace that HAS built-ins: on an
        older one there is no reserved-name guard at all, so allocators/equal/
        is an ordinary user method — and the name was the obvious one to pick
        back when equal wasn't built in.
      * a file declaring a reserved PARAMS key — see _RESERVED_PARAM_KEYS.
    Both are logged: the file is still on disk and only a rename/edit fixes
    it, which the user can't do if nothing ever says so."""
    root = os.path.join(WORKSPACE, "allocators")
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return []
    shadowed = builtin_method_params()  # {} on a workspace without built-ins
    out = []
    for name in entries:
        if name.startswith(".") or name == "__pycache__":
            continue
        if name in shadowed:
            _notice_daily(f"shadowed:{name}",
                          f"allocators/{name}/ is shadowed by the built-in method "
                          f"of that name and can no longer run — rename the directory")
            continue
        consts = _module_literals(os.path.join(root, name, "allocator.py"),
                                  _ALLOCATOR_CONSTS)
        if consts is None:
            continue
        declared = consts.get("PARAMS")
        # on the RAW declaration, before _json_safe_params: a reserved key
        # whose value isn't JSON-safe would otherwise be sanitized away into
        # an empty dict and the file would sail through the check that exists
        # to keep it out
        clash = [k for k in _RESERVED_PARAM_KEYS
                 if isinstance(declared, dict) and k in declared]
        if clash:
            _notice_daily(f"reserved_params:{name}",
                          f"allocators/{name}/ declares reserved PARAMS {clash} — "
                          f"lib/allocator.load refuses it, so it is not offered")
            continue
        # Same rule as lib/allocator.load's window guard: a method that reads
        # its window argument must declare PARAMS["lookback"], or the scripts
        # hand it no window and it fits on nothing — or worse, on everything.
        # Offering it would put a method in the picker that dies on selection.
        if (_uses_window(os.path.join(root, name, "allocator.py"))
                and not (isinstance(declared, dict) and "lookback" in declared)):
            _notice_daily(f"undeclared_window:{name}",
                          f"allocators/{name}/ reads its window but declares no literal "
                          f"PARAMS['lookback'] — PARAMS must be a plain dict literal with "
                          f"\"lookback\": <days>; until then it is not offered")
            continue
        # A declared window the page could never send: the listener holds
        # lookback to an integer 10–5000, and the page copies the declared
        # value into the field as-is — so anything outside that would be an
        # entry that dies on every click. Keep it off the page and say why.
        lb = declared.get("lookback") if isinstance(declared, dict) else None
        if "lookback" in (declared or {}) and (
                isinstance(lb, bool) or not isinstance(lb, int) or not 10 <= lb <= 5000):
            _notice_daily(f"bad_window:{name}",
                          f"allocators/{name}/ declares PARAMS['lookback'] = {lb!r}; "
                          f"it must be an integer 10–5000 days — not offered until fixed")
            continue
        out.append({
            "name": name,
            "display_name": str(consts.get("DISPLAY_NAME") or name),
            "description": str(consts.get("DESCRIPTION") or ""),
            "params": _json_safe_params(declared),
        })
    return out


def _mgmt_backtest_job():
    """manager/mgmt_job.json + the live progress file, or None."""
    root = os.path.join(WORKSPACE, "manager")
    job = _read_json(os.path.join(root, "mgmt_job.json"))
    if not isinstance(job, dict):
        return None
    job = dict(job)
    job["progress"] = None
    if job.get("status") == "running":  # a finished job's file is just the last tick
        prog = _read_json(os.path.join(root, "mgmt_progress.json"))
        if isinstance(prog, dict):
            job["progress"] = {"day": prog.get("day"), "total": prog.get("total")}
    return job


def _mgmt_backtest_result(job):
    """<output>/stats.json only for a finished job, and only when the file
    is that job's own output: same members (order-free), allocator and
    lookback, and a computed_at no earlier than the job's start. A running run's file is still the
    PREVIOUS result (the script writes it atomically at the end), and an
    agent running the script by hand later would otherwise have its numbers
    shown under the web's job parameters.

    Everything the file carries except managed_returns goes to the page
    as-is — including the top-level `lookback` (0 = the method declares no
    window and every day was out of sample), which the page compares against
    its own selection when it pinned one. Passthrough, not an allow-list: a
    field the scripts add next must not need an edit here to become visible."""
    if not job or job.get("status") != "done":
        return None
    output = job.get("output")
    # The listener writes this as "manager" or "allocators/<name>"; anything
    # else (hand-edited job file) is not followed.
    if (not isinstance(output, str) or not output or os.path.isabs(output)
            or ".." in output.replace("\\", "/").split("/")):
        return None
    stats = _read_json(os.path.join(WORKSPACE, output, "stats.json"))
    if not isinstance(stats, dict):
        return None
    # same rule as command_listener._mgmt_result_matches, including why the
    # lookback compared is the top-level one, and only when the job pinned it
    try:
        job_lookback = (job.get("params") or {}).get("lookback")
        ours = (sorted(stats.get("members") or []) == sorted(job.get("members") or [])
                and stats.get("allocator") == job.get("allocator")
                and (job_lookback is None or stats.get("lookback") == job_lookback)
                and float(stats.get("computed_at")) >= float(job.get("started_at") or 0))
    except (TypeError, ValueError, AttributeError):
        return None
    if not ours:
        return None
    out = {k: v for k, v in stats.items() if k not in _MGMT_STATS_DROP}
    wh = out.get("weights_history")
    if isinstance(wh, dict):
        try:
            points = sum(len(v) for v in wh.values())
        except TypeError:
            points = None  # a member's value isn't sized (hand-edited file)
        if points is None or points > _MGMT_WEIGHTS_MAX_POINTS:
            out.pop("weights_history", None)
        else:
            # Re-round here too: the 4dp lives in the script, which the agent
            # can edit. Non-numeric entries are left alone — the page's
            # all-or-nothing check drops the pane rather than half-drawing it.
            out["weights_history"] = {
                k: [round(x, 4) if isinstance(x, float) else x for x in v]
                for k, v in wh.items()
                if isinstance(v, list)
            }
    elif wh is not None:
        out.pop("weights_history", None)  # not a mapping; nothing can draw it
    return out


def manager_view():
    # builtin_methods / default_method: the built-in weighting methods THIS
    # workspace's manager.py declares, same entry shape as `allocators` (name /
    # display_name / description / params) with the default first, or both None
    # on a workspace that predates them (then the web keeps its single 「內建」
    # option, which the listener still resolves to slope).
    # Deliberately NOT folded into can_manage: 策略管理 works fine without the
    # names, and gating the whole subtab on them would take the feature away
    # from every machine that hasn't pulled blave-agent yet.
    builtin_methods, default_method = workspace_builtin_methods()
    view = {"can_manage": _workspace_manages(),
            "builtin_methods": builtin_methods, "default_method": default_method,
            "strategies": [], "allocators": [],
            "proposal": None, "backtest_job": None, "backtest": None}
    for key, fn in (("strategies", _manager_strategies),
                    ("allocators", _allocators),
                    ("backtest_job", _mgmt_backtest_job)):
        try:
            view[key] = fn()
        except Exception as e:  # noqa: BLE001 — this block must never sink the report
            print(f"[portfolio_reporter] manager.{key} failed: {type(e).__name__}",
                  file=sys.stderr)
    try:
        view["backtest"] = _mgmt_backtest_result(view["backtest_job"])
    except Exception as e:  # noqa: BLE001
        print(f"[portfolio_reporter] manager.backtest failed: {type(e).__name__}",
              file=sys.stderr)
    proposal = _read_json(os.path.join(WORKSPACE, "manager", "proposal.json"))
    view["proposal"] = proposal if isinstance(proposal, dict) else None
    return view


# ── 主機資源與配對狀態(平台側 SSH 巡檢退役後,這三件事只剩這條路上來)──────────
# 平台原本每小時 SSH 進每台機器收 disk/mem/gateway 與 allowFrom(openclaw/monitor.py
# 的部署掃描)。定期 SSH 進用戶機本來就貼著「用戶機唯讀」紅線,而且那支掃描的六項檢查
# 只剩這三個數字是 payload 蓋不掉的——所以把它們搬進這份回報,整支掃描退役。
# 每一項各自 try:取不到就是 None(平台當「這台不知道」),絕不能拖垮整份回報。
_TG_SERVICE = "blave-agent-telegram"
# nssm 走 chocolatey 裝(provision.ps1),排程任務的 PATH 不保證有它
_NSSM_FALLBACK = r"C:\ProgramData\chocolatey\bin\nssm.exe"
_TG_CHAT_IDS_MAX = 20


def _run(cmd, timeout=10):
    """外部指令的 stdout(失敗/逾時回 None)。errors="replace" 同檔內其餘 subprocess
    呼叫的理由:cp950 的 Windows 上嚴格解碼會丟 UnicodeDecodeError,那不是 OSError
    也不是 SubprocessError,會從 except 逃出去把整份回報帶走。"""
    try:
        out = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout


def _disk_pct():
    """根磁碟已用百分比(df 的 Use% 口徑:used /(used+avail),無條件進位)。"""
    try:
        if platform.system() == "Windows":
            usage = shutil.disk_usage(os.path.splitdrive(BASE)[0] + os.sep)
            return int(math.ceil(usage.used * 100.0 / usage.total)) if usage.total else None
        st = os.statvfs("/")
        used = st.f_blocks - st.f_bfree
        denom = used + st.f_bavail
        return int(math.ceil(used * 100.0 / denom)) if denom else None
    except (OSError, ValueError, ZeroDivisionError):
        return None


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def _memory():
    """(total_mb, avail_mb, swap_total_mb);任一項取不到就整組 None。

    平台判「快沒記憶體又沒 swap」要三個數字都在(monitor.py 的檢查 7 口徑),所以
    這裡不做半套。Windows 的 swap = 分頁檔總量減去實體記憶體(GlobalMemoryStatusEx
    的 TotalPageFile 含實體),負數視為 0。"""
    try:
        if platform.system() == "Windows":
            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return None, None, None
            mb = 1024 * 1024
            swap = max(0, int(stat.ullTotalPageFile) - int(stat.ullTotalPhys))
            return (int(stat.ullTotalPhys) // mb, int(stat.ullAvailPhys) // mb, swap // mb)
        info = {}
        with open("/proc/meminfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable", "SwapTotal"):
                    info[key] = int(rest.strip().split()[0]) // 1024  # kB → MB
        if len(info) < 3:
            return None, None, None
        return info["MemTotal"], info["MemAvailable"], info["SwapTotal"]
    except (OSError, ValueError, AttributeError, IndexError):
        return None, None, None


def _gateway_state():
    """Telegram bridge 服務的狀態,正常一律正規化成 "active"(Windows 的 NSSM 講
    SERVICE_RUNNING,Linux 的 systemd 講 active——平台只比一個字)。取不到回 None。"""
    if platform.system() == "Windows":
        out = _run(["nssm", "status", _TG_SERVICE])
        if out is None and os.path.isfile(_NSSM_FALLBACK):
            out = _run([_NSSM_FALLBACK, "status", _TG_SERVICE])
        if out is None:
            return None
        state = out.strip().replace("\x00", "").lower()
        return "active" if state == "service_running" else (state or None)
    out = _run(["systemctl", "is-active", _TG_SERVICE])
    return (out.strip() or None) if out is not None else None


def resources():
    mem_total, mem_avail, swap_total = _memory()
    return {
        "disk_pct": _disk_pct(),
        "mem_total_mb": mem_total,
        "mem_avail_mb": mem_avail,
        "swap_total_mb": swap_total,
        "gateway": _gateway_state(),
    }


def tg_chat_ids():
    """這台機器目前配對到的 Telegram chat id。

    平台的 fan-out router 靠 openclaw_instances.tg_chat_ids 判斷「這個人有沒有配對
    TG」,而那個欄位在 blave-agent 機隊唯一的更新來源就是退役掉的那支 SSH 掃描
    (_deploy_sync_chat_ids)——所以它必須跟著這份回報上來,兩件事同進同出。

    來源同掃描讀的那個檔(credentials/telegram-default-allowFrom.json,
    sync_notify_compat.py 從 config/telegram.json 同步過去的 lib/notify 相容檔);
    相容檔還沒同步時退回 config/telegram.json 自己的 allowed_chat_id。
    驗證照 /report-telegram 那道:只收 list、元素只收 int/str、截 20(平台再驗一次)。"""
    ids = None
    data = _read_json(os.path.join(BASE, "credentials",
                                   "telegram-default-allowFrom.json"))
    if isinstance(data, dict) and isinstance(data.get("allowFrom"), list):
        ids = data["allowFrom"]
    if ids is None:
        tg = _read_json(os.path.join(BASE, "config", "telegram.json"))
        chat_id = tg.get("allowed_chat_id") if isinstance(tg, dict) else None
        ids = [chat_id] if isinstance(chat_id, (int, str)) else []
    return [c for c in ids if isinstance(c, (int, str))
            and not isinstance(c, bool)][:_TG_CHAT_IDS_MAX]


def tg_pair_gen():
    """The pairing generation telegram_pairing.reset() stamped into telegram.json
    (None on a machine never reset from the web). The api only accepts tg_chat_ids
    from a report carrying its current generation right after an unlink/re-link —
    otherwise a report built before the reset would write the old chat back."""
    tg = _read_json(os.path.join(BASE, "config", "telegram.json"))
    gen = tg.get("pair_gen") if isinstance(tg, dict) else None
    return gen if isinstance(gen, str) else None


def _save_routing(cfg):
    """save_routing.report, never fatal: None (the pages then derive routes themselves, as on an
    older runtime) rather than a report that fails whole over one config the save would refuse."""
    try:
        return save_routing.report(cfg, WORKSPACE)
    except Exception as e:
        print(f"[portfolio_reporter] save_routing failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def build_report(reporter=None):
    # generation BEFORE the chat ids: a reset landing between the two reads then pairs
    # an old generation with the cleared chats (refused / harmless), never an old chat
    # with the new generation (which the api would accept and write back)
    pair_gen = tg_pair_gen()
    # {} = never configured (new machine); None = file there but unreadable. A client
    # that saves the whole amounts map from this report must refuse on None, or it
    # overwrites every key it could not see.
    cfg_path = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    cfg = _read_json(cfg_path) if os.path.exists(cfg_path) else {}
    if not isinstance(cfg, dict):
        cfg = None
    hb = _mtime(os.path.join(WORKSPACE_STATE, "heartbeat", "reconciler"))
    life = last_sign_of_life(WORKSPACE_STATE)
    last = last_reconcile()
    sched = scheduled_strategies()
    vens = venues()
    vens_unread = _venues_unread
    stopped = restart_stop(hb, cfg if isinstance(cfg, dict) else {}, vens)
    configured = portfolio_configured(cfg_path, hb, last)

    states = strategy_states()
    try:
        accounts_runtime_missing()   # before events.unsent() below: it rides this report
    except Exception as e:
        print(f"[portfolio_reporter] accounts_runtime_missing failed: {type(e).__name__}: {e}", file=sys.stderr)
    report = {
        "config": cfg,
        # 下單方式 as a current workspace lib resolves it — a config not saved
        # since the global setting has no execution_default and is derived
        # (exec_style.portfolio_execution)
        "execution_effective": exec_style.portfolio_execution(cfg) if isinstance(cfg, dict) else None,
        "states": states,
        # picked Type C with no live weights yet: their backtest's last row, a preview the page
        # labels as such (typec_previews); never traded on
        "previews": typec_previews(cfg, states),
        # the Taiwan-stock rows of 「各商品的總訊號部位」 in whole lots (tw_lots); display only
        "tw_lots": tw_lots(cfg, states, vens),
        # paper TW closes waiting for the open; 啟動下單 cancels them (deferred_close)
        "deferred_close": deferred_close(),
        # today's TWSE trading-day verdict, None = unknown (tw_trading_day)
        "tw_trading_day": tw_trading_day(),
        # every backtested Type A/C's last-row target, drafts included, with `latest`
        # (backtest_previews); its presence tells a shell this machine computes them
        "backtest_previews": backtest_previews(cfg, states),
        # None = signals recomputing normally (see signals_frozen)
        "signals_frozen": signals_frozen(cfg),
        # each strategy's amount currency, None = cannot be told (strategy_quote_ccy)
        "quote_ccy": quote_ccys(cfg),
        # None = couldn't tell (no crontab access), [] = genuinely nothing scheduled
        "scheduled": None if sched is None else sorted(sched),
        # names that run on a schedule line of their own (own_schedule): with no amount set and the reconciler
        # never started, the pages must not say nothing has started. None = the schedule did not read;
        # absent = the desktop, or an older runtime
        **({} if os.environ.get("BLAVE_AGENT_LOCAL") == "1" else {"own_schedule": own_schedule()}),
        "last_reconcile": last,
        # account_reader.py's output verbatim (None until its first run).
        # {read_at, venues: {id: {ok, equity, currency, positions, unrealized_total,
        # holdings, flows, error}}} — `flows` (external deposit/withdraw rolling window,
        # absent on libs without get_flows) rides along for the platform's
        # dual-track PnL ingest; no reporter change, shipped as-is.
        "account": _read_json(os.path.join(WORKSPACE, "manager", "account.json")),
        # newest-last order failures (lib/portfolio._record_order_error) — the
        # page must show a failed order, not sit silently on an empty 實際欄
        "order_errors": _read_json(os.path.join(WORKSPACE, "manager", "order_errors.json"), []),
        "orders": recent_orders(),
        # the original account's reconciler (several accounts: see trade_accounts below)
        "reconciler": {
            # heartbeat or progress stamp, whichever is newer: a long round is not a dead one
            "heartbeat_at": life,
            # alive = trading: a reconciler gated by the restart record keeps a
            # fresh heartbeat but sends nothing
            "alive": _fresh(life) and stopped is None,
            "stopped": stopped,
            # position reads failing, no HALT: retrying, nothing traded since `since` (read_outage())
            "outage": read_outage(),
        },
        # Whether the stop button will work at all. A listener that died leaves
        # a button that looks fine and does nothing — the page disables it
        # instead of letting the user believe they stopped trading.
        "command_listener": {
            "alive": _fresh(
                _mtime(os.path.join(WORKSPACE_STATE, "heartbeat", "command_listener"))
            )
        },
        # Halted and not-running are different facts and must not collapse into
        # one "not trading" line: one the user did on purpose, the other is a
        # fault. `blocked` turns "stopped" from a claim into something visible —
        # it is the count of orders the switch actually refused.
        "halt": halt_state(hb, last),
        "account_guard": account_guard(),
        # id not present in the dict = no key stored for it. Front end reads
        # this as venues[id] (web/.../workspace.html cxSupport()) — id present
        # with order/account both false = key saved, modules not built yet.
        "venues": vens,
        # True = .env is there but this build could not read it: `venues` is {} for that reason, not
        # because nothing is bound. Absent otherwise
        **({"venues_unread": True} if vens_unread else {}),
        # where each member routes after the next 下單設定 save (save_routing.report, the same
        # rule _cmd_amounts runs): {bound, default, routes}; the save dialog lists its orders from it
        "save_routing": _save_routing(cfg),
        # capability signals: the web hides controls the machine can't honor —
        # without this the 「暫停並全部平倉」 button halts only and LOOKS
        # successful. can_flatten keys on the actual artifact (flatten.py in
        # the workspace), which is also exactly the listener's own check —
        # true on any OS/generation whose workspace has the close-all layer —
        # except when 群益 is the only venue it could close and this identity
        # can't log in to SKCOM (see can_flatten()).
        "platform": platform.system(),
        # fleet adoption after a runtime promote / workspace update (api openclaw.fleet_versions);
        # None = file unreadable. The desktop's daemon.version is the same runtime file.
        "runtime_version": RUNTIME_VERSION,
        "workspace_version": atomic_file.read_version(os.path.join(WORKSPACE, "VERSION")),
        "can_flatten": can_flatten(vens),
        # 平倉後解除綁定 (command_listener close_then_unbind): offered only when the workspace's
        # flatten.py can be scoped to the venue and reports its result — keyed on the artifact,
        # like can_flatten. Absent (old runtime) = the pages offer keep-and-unbind only.
        "can_close_unbind": can_close_unbind(vens),
        # what the unbind box may offer (close_state()); its presence = close_then_unbind takes
        # `close_state: true` and may answer nothing_to_close / key_rejected
        "close_state": close_state(vens, own_positions_only(cfg, hb, last)),
        # an unbind sent with clear_book empties that venue's book (Wei 2026-11-06); absent or
        # false = it is kept either way, and the pages do not say the positions count as manual
        "unbind_clears_book": unbind_clears_book(),
        # amounts takes if_idle (refused RECONCILER_ALIVE with a reconciler alive, nothing written);
        # absent = an older runtime, the desktop does not auto-save after connecting
        "amounts_if_idle": True,
        # bound venues this machine can't close (群益 under a non-Administrator identity):
        # close_then_unbind keeps their positions and unbinds them with the rest
        "close_unbind_manual": manual_close_venues(vens),
        # the last close-all's result as flatten.py wrote it: done_at null = still running;
        # unclosed [{key, venue, why, msg}] / unconfirmed [key] = what stopped the unbind
        "last_flatten": _small_json(os.path.join(WORKSPACE_STATE, "last_flatten.json")),
        # a close_then_unbind waiting ({held: false}) or stopped ({held: true, why}); None = none
        "unbind_after_close": unbind_after_close_view(),
        # TAIFEX regular session on the machine's corrected clock (lib/tw_clock; holidays not
        # known): {open, next_open (epoch s)}. None = this workspace has no tw_clock
        "txf_session": txf_session(),
        # close-all while 台指期 is shut: true = sent, a refusal is a failure (nothing scheduled);
        # false = an older lib defers it to the first round after the open (deferred_close)
        "txf_close_refuses": txf_close_refuses(),
        # self_ledger: whether this machine diffs against the bot's own book —
        # the web's stop dialog phrases what 「關閉 bot 部位」actually closes
        # from this (bot's book only vs the whole account), the desktop's
        # start dialog whether manual positions can be touched.
        "self_ledger": own_positions_only(cfg, hb, last),
        # can_trade_portfolio: a Type C strategy may be funded (the pages unlock it)
        "can_trade_portfolio": can_trade_portfolio(),
        # can_preview_signal: `signal_preview {names}` computes a signal without saving, scheduling
        # or trading anything; signal_preview.items = how each run stands. Absent = older runtime
        "can_preview_signal": can_preview_signal(),
        "signal_preview": {"items": signal_preview_items()},
        # can_paper_twstock: a TW stock strategy may be funded on paper (the
        # pages lift their TWD lock). Absent = old runtime: keep the lock.
        "can_paper_twstock": can_paper_twstock(),
        # can_switch_contract: the 標的 cell may switch a 台指期 strategy between
        # TXF / MXF / TMF (config["contracts"]). Absent = old runtime: the page
        # must not offer it, and the api refuses `contracts` without it.
        "can_switch_contract": can_switch_contract(hb, last),
        # can_wait_start: whether the workspace's reconcile path understands
        # state/signal_gate.json (the 「啟動,等新訊號才進場」 option) — keyed
        # on the actual artifact like can_flatten, so the web never offers a
        # start mode the machine would silently ignore (an old workspace
        # ignoring the gate degrades resume_wait to a full catch-up resume).
        "can_wait_start": _workspace_has_signal_gate(),
        # start_checks_route: 啟動下單 is refused while a member is routed to a venue with no key
        # pair here (command_listener._routing_block), and the workspace's order path refuses an
        # entry on such a label (lib/venue_wiring.route_gate). Absent / false = one half is older
        "start_checks_route": _workspace_has_route_gate(),
        # can_wait_reduce: the workspace's gate releases a reduce while waiting (lib/portfolio
        # WAIT_REDUCE_MIN_SHRINK, the same lib that writes wait_reduce / wait_position / wait_amount
        # into the snapshot): the start dialog's 等新訊號 line says 「只減不加」 only then
        "can_wait_reduce": _workspace_can_wait_reduce(),
        # strategies whose code changed after their last successful backtest (the save refuses to
        # fund them, STALE_BACKTEST): the picker marks them before the save. Absent = old runtime
        "stale_backtest": stale_backtests(),
        # the runtime re-backtests an unfunded stale strategy by itself (command_listener._auto_bt_*):
        # the picker reads auto_backtest for why a row cannot be ticked yet. Absent = old runtime
        "can_auto_backtest": True,
        "auto_backtest": auto_backtests(stale_backtests()),   # cached: two stats per strategy
        # downtime pause (lib/downtime.py): a stop that crossed a bar close
        # froze every live strategy; the exit is the whole-machine start
        # (resume / resume_wait), which ends every pause. `downtime_pause` is
        # the per-strategy detail of what is frozen; no page renders a
        # per-strategy confirmation card any more.
        "can_downtime_pause": _workspace_has_downtime_pause(),
        # this runtime takes the `workspace_update` command (runtime/ws_update.py): the
        # desktop's 更新雲端主機 sends it instead of opening a local agent turn; absent =
        # older runtime, the app falls back to the turn (spec cloud-workspace-update-command-0160 §2.9)
        "can_ws_update": True,
        # an added exchange account is not paused (Wei 12-21): it trades once given an amount, and its
        # trade_accounts row says `starting` until its reconciler's first beat. Absent = older runtime
        "can_add_unpaused": True,
        # can_wait_account: `amounts {allocations, wait_account}` is taken — what the save gives that
        # account waits for the next signal. An older runtime ignores the key and buys at once: the pages
        # never send it without this, and the api refuses it
        "can_wait_account": can_wait_account(),
        "downtime_pause": downtime_pause_view(cfg, last),
        # 策略管理 subtab: member figures, allocators, the last proposal and
        # the walk-forward job/result (see manager_view). can_manage keys the
        # web's 「機器尚未更新」 fallback exactly like can_flatten/can_wait_start.
        "manager": manager_view(),
        # 磁碟／記憶體／gateway 與配對的 chat id:平台側 SSH 巡檢退役後改走這裡
        # (見 resources / tg_chat_ids)
        "resources": resources(),
        "tg_chat_ids": tg_chat_ids(),
        "tg_pair_gen": pair_gen,
        # 機器側 P1／P2 事件(state/events.jsonl 裡水位線以上的那些)。平台照 id
        # 去重、落 agent_event 再 fan-out,回應的 acked_through 由 main() 寫回。
        "events": events.unsent(),
        "reported_at": int(time.time()),
    }
    # which sender: timer / web_bridge / telegram_bridge. The bridges are long-lived and
    # all write the same api key, so fleet_versions splits runtime_version by this.
    if reporter is not None:
        report["reporter"] = reporter
    # False = amounts were never saved AND the reconcile that runs next is the
    # read-only one (places nothing, closes included, until a save). None = the
    # key is left out: see portfolio_configured() — an absent key is the pages'
    # old-machine branch, which warns about closing.
    if configured is not None:
        report["portfolio_configured"] = configured
    upd = workspace_update()
    if upd is not None:
        report["workspace_update"] = upd
    # 群益 cloud connect progress (runtime/capital_connect.py) — the one status
    # the desktop app and the web both render; absent until a step has run
    cap = _read_json(os.path.join(WORKSPACE_STATE, "capital_connect.json"))
    if isinstance(cap, dict):
        import capital_connect
        report["capital_connect"] = dict(cap, login_stop=capital_connect.login_stop())
    # 群益 on the desktop app (runtime/capital_local.py): the app's connect modal reads this one
    capl = _read_json(os.path.join(WORKSPACE_STATE, "capital_local_connect.json"))
    if isinstance(capl, dict):
        report["capital_local_connect"] = capl
    # 達錢 TOUCHANCE on the Windows desktop app (runtime/touchance_local.py): the data page reads this one
    tcc = _read_json(os.path.join(WORKSPACE_STATE, "touchance_connect.json"))
    if isinstance(tcc, dict):
        report["touchance_connect"] = tcc
    pres = _read_json(os.path.join(WORKSPACE_STATE, "president_connect.json"))
    if isinstance(pres, dict):
        # a failed 統一 login stopped logins (lib/president_vault STOP): {kind, at} — the
        # page shows the class and a 「確認登入」; nothing retries by itself
        stop = _read_json(os.path.join(WORKSPACE_STATE, "president_login_stop.json"))
        if isinstance(stop, dict):
            pres = dict(pres, login_stop={"kind": str(stop.get("kind") or "UNKNOWN"), "at": stop.get("at")})
        report["president_connect"] = pres
    # 永豐期貨 connect progress (runtime/sinopac_connect.py: cloud steps and the desktop's
    # sinopac_local), plus a worker login STOP as {reason, at}: the page's 〔重新登入〕 and its reason line
    spc = _read_json(os.path.join(WORKSPACE_STATE, "sinopac_connect.json"))
    if isinstance(spc, dict):
        stop = _read_json(os.path.join(WORKSPACE_STATE, "sinopac_login_stopped.json"))
        if isinstance(stop, dict):
            spc = dict(spc, login_stop={"reason": str(stop.get("reason") or "UNKNOWN"), "at": stop.get("at")})
        # the worker retrying a login that got no answer (lib/sinopac_worker RETRY_PATH, an open streak):
        # the page's p-retry {time}; absent when it is not retrying
        rt = _read_json(os.path.join(WORKSPACE_STATE, "sinopac_login_retry.json"))
        if isinstance(rt, dict) and rt.get("since") and not isinstance(stop, dict):
            spc = dict(spc, login_retry={"retry_at": rt.get("retry_at"), "since": rt.get("since"),
                                         "failures": rt.get("failures")})
        # the worker's account queries per Taipei day (lib/sinopac_worker COUNT_PATH; 永豐 closes the API past
        # 1,000 a day): yesterday's final count and today's so far
        qc = _read_json(os.path.join(WORKSPACE_STATE, "sinopac_query_count.json"))
        days = qc.get("days") if isinstance(qc, dict) else None
        if isinstance(days, dict) and days:
            spc = dict(spc, queries={d: days[d] for d in sorted(days)[-2:] if isinstance(days[d], dict)})
        report["sinopac_connect"] = spc
    # 富邦期貨 on the desktop app (runtime/fubon_connect.py): the same two, classes only (the STOP and retry files also
    # hold 富邦's own sentence)
    fbc = _read_json(os.path.join(WORKSPACE_STATE, "fubon_connect.json"))
    if isinstance(fbc, dict):
        stop = _read_json(os.path.join(WORKSPACE_STATE, "fubon_login_stopped.json"))
        rt = _read_json(os.path.join(WORKSPACE_STATE, "fubon_login_retry.json"))
        if isinstance(stop, dict):
            fbc = dict(fbc, login_stop={"reason": str(stop.get("reason") or "UNKNOWN"), "at": stop.get("at")})
        elif isinstance(rt, dict) and rt.get("error"):  # `since` is empty for a wait over the market's closed hours
            fbc = dict(fbc, login_retry={k: rt.get(k) for k in ("retry_at", "since", "failures")})
        report["fubon_connect"] = fbc
    caps = runtime_caps()
    if caps:
        report["caps"] = caps
    accts = trade_accounts(vens, report["halt"].get("freeze", True), cfg,
                           machine_halted=report["halt"].get("halted") is True, stopped=stopped)
    if accts is not None:
        report["trade_accounts"] = accts
        report["orders"] = _stamp_accounts(report["orders"])
        report["order_errors"] = _stamp_accounts(report["order_errors"])
        # top-level `reconciler` = the original account's reconciler; with none left, the first listed
        # account's (spec §8). Each account's own is trade_accounts[].alive / heartbeat_at
        if not any(e["bound"] and not _SCOPED_ACCOUNT_RE.match(e["id"]) for e in accts) and accts:
            first = next((e for e in accts if e["bound"]), accts[0])
            report["reconciler"] = dict(report["reconciler"], heartbeat_at=first["heartbeat_at"],
                                        alive=first["alive"] and report["reconciler"]["stopped"] is None)
    fnd = funded(cfg)
    if fnd is not None:
        report["funded"] = fnd
    # which feed the last 台指期 live tick read its bars from (lib/data._with_broker_tail: 達錢, the bound
    # 統一 / 群益, or Blave) — the trade page's one-line 「行情:…」
    src = _read_json(os.path.join(WORKSPACE_STATE, "twfutures_live_source.json"))
    if isinstance(src, dict):
        report["twfutures_live_source"] = src
    # Hyperliquid's public addresses (spec hyperliquid v13 §26.2 e): the api's precheck and expiry notice; absent with
    # no Hyperliquid here
    hla = hyperliquid_connect.hl_addresses()
    if hla is not None:
        report["hl_addresses"] = hla
    # 這版 runtime 認得 team_mode:api 只對報 true 的主機開團隊主機(deploy_lock.machine_capable),單人主機也帶
    report["team_capable"] = True
    # 團隊主機:team_host、deploy_lock(持有者與放開時間)、team_config_version(存檔版本);單人主機不帶
    report.update(team_host.report_fields(WORKSPACE_STATE))
    return report


WORKSPACE_UPDATE_TTL_S = 24 * 3600
# `applying` is written before the run and overwritten only when the run ends;
# a script killed in between (ssh timeout, turn end, reboot) never writes again
# and the desktop would draw 更新中… for the whole day. A healthy run is at most
# --wait-busy 600 plus the copy, so past this the run is dead.
WORKSPACE_UPDATE_APPLYING_TTL_S = 20 * 60


def workspace_update():
    """manager/update_workspace.py's state/workspace_update.json verbatim
    ({state: applying|done|failed, outcome, from, to, restarted, reason,
    replaced_changed, backup_dir, ...}) while it is under a day old — the
    desktop draws 更新中… from `applying` and the one line after from `done`.
    Older, or unreadable: absent — a stale line must not come back every
    report for ever. An `applying` older than WORKSPACE_UPDATE_APPLYING_TTL_S
    is reported as the failure it is, in status_doc's shape."""
    path = os.path.join(WORKSPACE_STATE, "workspace_update.json")
    mt = _mtime(path)
    if not mt or time.time() - mt >= WORKSPACE_UPDATE_TTL_S:
        return None
    doc = _read_json(path)
    if not (isinstance(doc, dict) and doc.get("state")):
        return None
    if doc["state"] == "applying" and time.time() - mt >= WORKSPACE_UPDATE_APPLYING_TTL_S:
        doc = dict(doc, state="failed", outcome="error", restarted=False,
                   reason="applying timed out", replaced_changed=[], backup_dir=None,
                   restart_stopped=False, version_written=False)
    return doc


TXF_FAMILY = ("TXF", "MXF", "TMF")


def execution_contract(name, symbol, cfg, mirror=None):
    """lib/portfolio.execution_symbol, read off the files (this runtime never
    imports the workspace lib): the contracts override of a TXF-family strategy,
    the UI mirror's copy first when it carries the key."""
    s = symbol or ""
    root = s[:-2] if s.endswith("R1") and len(s) > 2 else s
    if root not in TXF_FAMILY:
        return symbol
    src = mirror if isinstance(mirror, dict) and "contracts" in mirror else cfg
    contracts = (src or {}).get("contracts") if isinstance(src, dict) else None
    want = contracts.get(name) if isinstance(contracts, dict) else None
    return want if want in TXF_FAMILY else symbol


def downtime_pause_view(cfg, last):
    """state/downtime_pause.json joined per strategy with:
    what the strategy wants now, what the account holds, and where the current
    direction began. None when nothing is paused. Read as JSON only — the
    workspace's own code is never imported here."""
    doc = _read_json(os.path.join(WORKSPACE_STATE, "downtime_pause.json"))
    entries = doc.get("strategies") if isinstance(doc, dict) else None
    if not isinstance(entries, dict) or not entries:
        return None
    # the UI-authoritative amounts, same precedence as lib.portfolio
    mirror = _read_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
    amounts = (mirror or {}).get("amounts") if isinstance(mirror, dict) else None
    if not isinstance(amounts, dict):
        amounts = (cfg or {}).get("amounts") if isinstance(cfg, dict) else None
    amounts = amounts if isinstance(amounts, dict) else {}
    snap_target = (last or {}).get("target") if isinstance(last, dict) else None
    snap_actual = (last or {}).get("actual") if isinstance(last, dict) else None
    rows = []
    for name in sorted(entries):
        entry = entries[name]
        if not isinstance(entry, dict):
            entry = {}  # an entry shape this runtime does not know is still FROZEN — show it
        state = _read_json(os.path.join(WORKSPACE, "strategies", name, "state.json"))
        state = state if isinstance(state, dict) else {}
        symbol = state.get("symbol")
        key = symbol.replace("-", "").upper() if isinstance(symbol, str) and symbol else None
        key = execution_contract(name, key, cfg, mirror)
        paper = ((cfg or {}).get("exchanges") or {}).get(name) == "paper" if isinstance(cfg, dict) else False
        # a TW stock on paper is held as cash shares whatever MARKET says (lib/portfolio._paper_tw_market)
        if key and (_strategy_market(name) == "spot" or (paper and _TW_STOCK_RE.match(key))):
            key += "@spot"
        try:
            position = float(state.get("position", 0))
            amount = float(amounts.get(name, 0))
        except (TypeError, ValueError):
            position, amount = None, None
        t_row = snap_target.get(key) if isinstance(snap_target, dict) and key else None
        others = sorted(
            c.get("strategy") for c in (t_row or {}).get("contributors") or []
            if isinstance(c, dict) and c.get("paused") and c.get("strategy") != name)
        since = state.get("direction_since")
        rows.append({
            "name": name,
            "status": entry.get("status") if entry.get("status") in ("pending", "hold", "wait") else "pending",
            "interval": entry.get("interval"),
            "missed_bars": entry.get("missed_bars"),
            "decided_at": entry.get("decided_at"),
            "symbol": key,
            # every key frozen on this strategy's account — the one it trades
            # now plus any it traded when paused (a SYMBOL changed mid-pause)
            "frozen_keys": sorted((entry.get("keys") or {}) if isinstance(entry.get("keys"), dict) else {}),
            "position": position,
            "amount": amount,
            "target_usd": None if position is None else round(position * amount, 2),
            # the ACCOUNT's position on that symbol (all strategies netted) —
            # None until a reconcile round has read it
            "actual": snap_actual.get(key) if isinstance(snap_actual, dict) and key else None,
            "symbol_frozen_by": others,
            "direction_since": since if isinstance(since, dict) else None,
            "signal_updated_at": _mtime(os.path.join(WORKSPACE, "strategies", name, "state.json")),
        })
    gaps = [g for g in doc.get("gaps") or [] if isinstance(g, list) and len(g) >= 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in g[:2])]
    return {
        "detected_at": doc.get("detected_at"),
        "down_from": min((g[0] for g in gaps), default=None),
        "down_to": max((g[1] for g in gaps), default=None),
        "offline_s": int(sum(g[1] - g[0] for g in gaps)) if gaps else None,
        "sources": sorted({str(g[2]) for g in gaps if len(g) > 2}),
        "strategies": rows,
    }


def _workspace_has_downtime_pause():
    """lib/downtime.py AND a portfolio.py that freezes on it — the workspace
    updates file by file, and lib/downtime.freeze_wired refuses to pause on the
    same condition. Bytes for the reason given below."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), "rb") as f:
            wired = b"downtime.frozen()" in f.read()
    except OSError:
        return False
    return wired and os.path.isfile(os.path.join(WORKSPACE, "lib", "downtime.py"))


def _workspace_has_signal_gate():
    # Bytes, not text — same reason as _workspace_manages: the workspace files
    # are UTF-8 with CJK comments and the Windows fleet's default text encoding
    # (cp950) either raises mid-read or mojibakes them, and a DBCS lead byte
    # eating the next ASCII one makes the search silently miss. Do not "tidy"
    # this back into open()/str.
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), "rb") as f:
            return b"signal_gate" in f.read()
    except OSError:
        return False


def _workspace_has_route_gate():
    # bytes, for the reason given in _workspace_has_signal_gate
    try:
        with open(os.path.join(WORKSPACE, "lib", "venue_wiring.py"), "rb") as f:
            return b"def route_gate(" in f.read()
    except OSError:
        return False


def can_wait_account():
    """This machine takes accounts and its lib reads each account's own signal gate."""
    return bool(runtime_caps()) and _workspace_has_signal_gate()


def _workspace_can_wait_reduce():
    # bytes, for the reason given in _workspace_has_signal_gate
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), "rb") as f:
            return b"WAIT_REDUCE_MIN_SHRINK" in f.read()
    except OSError:
        return False


_STALE_CACHE = {}
AUTO_BT_FILE = "auto_bt.json"   # = command_listener.AUTO_BT_FILE
AUTO_BT_STATUSES = ("queued", "waiting", "running", "failed")
AUTO_BT_ERRS = ("LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK", "REFUSED", "NO_TRADES", "DATA_STOP",
                "TIMEOUT", "EXIT", "MINT_FAILED", "DATA", "NO_DATA")   # = command_listener.AUTO_BT_ERRS
AUTO_BT_WHY = ("signed_out", "no_card", "no_balance", "no_plan", "plan_failed", "unknown", "relogin")   # = command_listener._DATA_ACCESS_VALUES


def auto_backtests(stale):
    """{name: {status, at, err?, why?, est_s?}} for the `stale` names whose automatic re-backtest
    record (strategies/<name>/auto_bt.json, command_listener) is about the file as it is now (its
    raw hash): an edit since makes the record moot until the watcher writes a new one. `err` only
    when failed, from AUTO_BT_ERRS (else EXIT); `why` only with NO_DATA; `est_s` = the strategy's
    last measured run (.perf_cost.json) while it waits or runs. Gone on success."""
    import strategy_reporter as sr
    import refresh_capacity
    out = {}
    for name in stale:
        sdir = os.path.join(WORKSPACE, "strategies", name)
        try:
            doc = atomic_file.load_json(os.path.join(sdir, AUTO_BT_FILE), encoding="utf-8")
            with open(os.path.join(sdir, "strategy.py"), "rb") as f:
                h = sr.raw_code_hash(f.read())
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or doc.get("hash") != h:
            continue
        status, at = doc.get("status"), doc.get("at")
        if status not in AUTO_BT_STATUSES or isinstance(at, bool) or not isinstance(at, int):
            continue
        row = {"status": status, "at": at}
        if status == "failed":
            row["err"] = doc.get("err") if doc.get("err") in AUTO_BT_ERRS else "EXIT"
            if row["err"] == "NO_DATA" and doc.get("why") in AUTO_BT_WHY:
                row["why"] = doc["why"]
        else:
            est = refresh_capacity.last_seconds(sdir)
            if est:
                row["est_s"] = max(1, int(round(est)))
        out[name] = row
    return out


def stale_backtests():
    """Sorted names whose strategy.py is not the code of a stored version (strategy_reporter
    .backtest_stale, the save's own comparison). Cached per strategy on its file's and its index's
    mtime and size and on whether the workspace lib renames (the stored code is then compared
    name-blind), so an unchanged workspace costs two stats per strategy."""
    import strategy_reporter as sr
    root = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out, seen, renames = [], set(), sr.lib_renames()
    for name in names:
        code = os.path.join(root, name, "strategy.py")
        idx = os.path.join(root, name, "versions", "index.json")
        try:
            c, i = os.stat(code), os.stat(idx)
        except OSError:
            continue
        stamp = (c.st_mtime_ns, c.st_size, i.st_mtime_ns, i.st_size, renames)
        seen.add(name)
        hit = _STALE_CACHE.get(name)
        if not hit or hit[0] != stamp:
            hit = _STALE_CACHE[name] = (stamp, sr.backtest_stale(name))
        if hit[1]:
            out.append(name)
    for gone in set(_STALE_CACHE) - seen:
        del _STALE_CACHE[gone]
    return out


def _declared_builtins():
    """({name: spec}, default_method) exactly as THIS workspace's manager.py
    declares them, or ({}, None) on one that predates them / can't be read.

    manager.py's BUILTIN_METHODS is the fact, read as a literal with ast the
    same way _allocators() reads an allocator file (never imported). Only
    well-formed entries survive: a non-str name or non-dict spec is not a
    method, and dropping them here also keeps the caller's sort from comparing
    a str against whatever that key is."""
    consts = _module_literals(os.path.join(WORKSPACE, "manager", "manager.py"),
                              _BUILTIN_CONSTS) or {}
    methods = consts.get("BUILTIN_METHODS")
    default = consts.get("DEFAULT_METHOD")
    if not isinstance(methods, dict) or not isinstance(default, str):
        return {}, None
    clean = {n: s for n, s in methods.items()
             if isinstance(n, str) and isinstance(s, dict)}
    return (clean, default) if clean else ({}, None)


def builtin_method_params():
    """{method name: the params that method declares} from manager.py — {} on
    a workspace that predates the named built-ins. The listener's source for
    which names are methods at all and which knobs each one admits."""
    methods, _default = _declared_builtins()
    return {n: _json_safe_params(s.get("params")) for n, s in methods.items()}


def allocator_declared_params(name):
    """The PARAMS an allocator FILE declares, or None when the file can't be
    read or parsed. None is "can't tell", not "declares nothing": the listener
    only refuses a knob it can positively see is undeclared, and a file this
    process can't parse isn't in the picker to be chosen from anyway."""
    consts = _module_literals(
        os.path.join(WORKSPACE, "allocators", name, "allocator.py"), ("PARAMS",))
    if consts is None:
        return None
    declared = consts.get("PARAMS")
    return declared if isinstance(declared, dict) else {}


def script_knows_builtins(script):
    """Whether manager/<script> selects a built-in method BY NAME. Per script,
    not per workspace: they update together in principle and separately in
    practice, and the two commands must not be gated on each other — the one
    whose script is current can still name the method it means.
    Byte-grep, because management_backtest.py imports the name rather than
    declaring it (and bytes for the cp950 reason _workspace_manages documents)."""
    try:
        with open(os.path.join(WORKSPACE, "manager", script), "rb") as f:
            return b"BUILTIN_METHODS" in f.read()
    except OSError:
        return False


def workspace_builtin_methods():
    """(methods, default_method) for the PICKER — entries in the same shape as
    _allocators() (name / display_name / description / params), default first,
    or (None, None) unless BOTH manager scripts know the names.

    Both, deliberately: this list is what the page offers, and an option that
    works for the optimise button and dies on the backtest one is worse than
    not offering it. The listener is the half that goes per-script (see
    script_knows_builtins), because there it can still do the right thing for
    the command actually being run.

    `params` is the load-bearing field — it decides which inputs the page
    draws, so a copy kept here would eventually offer a field the script
    doesn't know. display_name/description ride along verbatim for the
    allocator-shaped contract; the page uses its own i18n for built-ins.
    """
    methods, default = _declared_builtins()
    if not methods or not all(script_knows_builtins(s) for s in
                              ("manager.py", "management_backtest.py")):
        return None, None
    out = []
    # default first, the rest alphabetical — the picker's order is this list's
    for name in sorted(methods, key=lambda n: (n != default, n)):
        spec = methods[name]
        out.append({
            "name": name,
            "display_name": str(spec.get("display_name") or name),
            "description": str(spec.get("description") or ""),
            "params": _json_safe_params(spec.get("params")),
        })
    return out, default


def _workspace_manages():
    """Whether both manager scripts take the flags the listener sends. One is
    the optimise (manager.py), the other the walk-forward
    (management_backtest.py); on a half-updated workspace one of the two
    buttons would still die on argparse, so either one missing is a no.
    Unreadable counts as a no — offering the control is the costly mistake.
    Read as bytes: these files are UTF-8 with CJK comments and Windows' default
    text encoding would raise on them.

    Also no when management_backtest.py imports the built-in method table from a
    manager.py that doesn't declare it: that half of an update dies at IMPORT
    time, before argparse, and the user gets a raw traceback. Same "either one
    is a no" rule — it costs the still-working optimise button on such a
    machine, which is the trade this function has always made."""
    for script in ("manager.py", "management_backtest.py"):
        try:
            with open(os.path.join(WORKSPACE, "manager", script), "rb") as f:
                if b"--members" not in f.read():
                    return False
        except OSError:
            return False
    if script_knows_builtins("management_backtest.py") and not builtin_method_params():
        return False
    return True


def report(payload, token=None):
    token = token or PROXY_TOKEN
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        API_URL,
        data=data,
        headers={"Content-Type": "application/json", "x-api-key": f"proxy-{token}"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode()


def _handle_ack(resp):
    """回應的 acked_through=平台已收下的最大事件 id。寫回 state/events.acked,
    下一輪只送比它新的,並在水位線以下輪替檔案。

    回應解不出 acked_through(舊版 api、或是被中間層改寫過的 body)就什麼都不做:
    事件留在檔裡下一輪再送,平台照 id 去重,重送的成本只有頻寬。"""
    try:
        acked = json.loads(resp).get("acked_through")
    except (ValueError, TypeError, AttributeError):
        return
    if not isinstance(acked, int) or isinstance(acked, bool) or acked <= 0:
        return
    events.save_acked(acked)
    dropped = events.rotate()
    if dropped:
        print(f"[portfolio_reporter] events rotated: {dropped} acked line(s) dropped",
              file=sys.stderr)


def main():
    if not PROXY_TOKEN:
        print("[portfolio_reporter] BLAVE_PROXY_TOKEN not set; exiting", file=sys.stderr)
        sys.exit(1)
    payload = build_report(reporter="timer")
    heal_rec = kline_cache_heal.read_record()
    if heal_rec:
        payload["kline2_heal"] = heal_rec
    try:
        payload["sdk"] = sdk_sync.report()
    except Exception as e:
        print(f"[portfolio_reporter] sdk status failed: {e}", file=sys.stderr)
    try:
        resp = report(payload)
        print(f"[portfolio_reporter] reported: {resp}", file=sys.stderr)
    except Exception as e:
        print(f"[portfolio_reporter] report failed: {e}", file=sys.stderr)
        sys.exit(1)
    # 回報成功之後才動水位線:回報失敗=平台沒收到,事件必須留著下一輪重送
    _handle_ack(resp)
    # 排在回報之後:這支是缺席偵測的心跳,一次性的快取修補不准拖慢或打掛它
    try:
        kline_cache_heal.run()
    except Exception as e:
        print(f"[portfolio_reporter] kline cache heal failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
