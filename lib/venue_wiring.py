"""
Auto-wiring: routes the reconciler through the machine's OFFICIAL venue libs.

Why this exists (measured 2026-08-04/05 on the onboarding test machine): the
reconciler template shipped with NotImplementedError stubs and relied on the
agent hand-wiring them per venue. Three failure modes followed — a venue whose
official libs were all present still crash-looped on the stubs ("page says
ready, reconciler is a shell"); rebinding to another exchange left the old
hand-wiring pointed at a venue whose keys were gone (auto-halt storms); and
every hand-wiring re-implemented the same USD-diff mapping with fresh bugs.
This module IS that mapping, written once, with every harvested fix baked in.

Scope: venues whose BOTH lib/account_{id}.py AND lib/order_{id}.py ship
officially (see references/exchange-connect.md rule 2). Venues without
official libs still need a hand-wired reconciler — the template's stubs say
how. Taiwan brokers (hand-wired signed-diff blocks) are NOT routed here.

Key contract (lib/portfolio): plain "BTCUSDT" keys = perp/swap,
"BTCUSDT@spot" = spot inventory (market_key/split_key); spot actuals come
from spot_scope() so removing a spot strategy sells its inventory down and
personal coins never enter.
"""
import ast
import importlib
import inspect
import json
import logging
import math
import os
import re
import time
from datetime import datetime

from lib import guard, venue_traits

# half-updated workspace: an older lib/guard.py or lib/venue_traits.py (the update keeps one the user
# edited) has neither name — one exchange account per machine then; an account's process does not run
def _one_account_path(path, account=None):
    if account or os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/guard.py predates exchange accounts: this account's process cannot run on it")
    return path


p = getattr(guard, "p", None) or _one_account_path
def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()
from lib.portfolio import load_portfolio_config, market_key, split_key, spot_scope
try:
    from lib.winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)


_ENV_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)_API_KEY\s*=", re.IGNORECASE)
_RESERVED_PREFIXES = {"BLAVE"}
_NON_AUTO = venue_traits.venues("auto_wire", False)  # TW brokers (signed-diff contract)


def read_env(path=".env"):
    """Minimal .env parse — the dict shape every lib takes. An account's process gets only that
    account's keys (lib.accounts.read)."""
    from lib import accounts
    return accounts.read(path)


# Deployment redline L2 (spec §3.2): manager/credentials.ui.json is written by
# the platform runtime on every bind — a web bind, or the chat bind through
# lib.venue.bind (AGENTS.md › Exchange API Keys) — the venue ids (paper
# included) whose credential pair went through that writer. When it exists,
# only those ids can route; keys an agent hand-writes into .env never become a
# live venue. Missing/corrupt manifest = fail-open (pre-manifest machines
# unchanged). Warn-once set is process-lifetime — official_venues runs every
# reconcile round and must not spam the log; the USER notify (spec §3.2, a
# filtered venue means "looks bound, will not trade" and staying silent hides
# it) has its own 24h stamp-file cooldown, same pattern as lib/portfolio's
# _ui_override_alert.
_CRED_MANIFEST_PATH = "manager/credentials.ui.json"
_MANIFEST_ALERT_STAMP_PATH = "state/ui_credentials_alert"
_MANIFEST_ALERT_COOLDOWN_S = 24 * 3600
_MANIFEST_ALERT_MSG = ("機器上的交易所金鑰與投資組合頁的綁定不一致,"
                       "以投資組合頁為準——請在投資組合頁重新連接交易所")
_manifest_filtered_warned = set()


def _ui_bound_ids():
    """Lowercased venue ids from the UI bind manifest, or None when
    absent/invalid (fail-open — see comment above)."""
    try:
        ids = load_json(_CRED_MANIFEST_PATH).get("ids")
        if not isinstance(ids, list):
            return None
        return {str(i).lower() for i in ids}
    except (OSError, ValueError, AttributeError):
        return None


def _manifest_filtered_alert(vid):
    """A vid with keys+libs got filtered by the manifest: log once per
    process, and tell the user once per 24h (stamp written BEFORE sending so
    a slow send can't spam; failed stamp still sends — same trade-off as
    lib/portfolio._ui_override_alert)."""
    if vid not in _manifest_filtered_warned:
        _manifest_filtered_warned.add(vid)
        logging.warning(
            f"[venue_wiring] {vid} has keys+libs but is not in the web bind "
            f"manifest ({_CRED_MANIFEST_PATH}) — not routed; bind it from the "
            f"投資組合 page")
    # 事件在 24h stamp 之前落檔:那個 stamp 是給 Telegram 那一半的,平台自己去重。
    try:
        from lib.events import emit
        emit("venue_unbound", venue=vid)
    except Exception:
        pass
    try:
        if os.path.exists(_MANIFEST_ALERT_STAMP_PATH) and \
                time.time() - os.path.getmtime(_MANIFEST_ALERT_STAMP_PATH) \
                < _MANIFEST_ALERT_COOLDOWN_S:
            return
        os.makedirs(os.path.dirname(_MANIFEST_ALERT_STAMP_PATH), exist_ok=True)
        with open(_MANIFEST_ALERT_STAMP_PATH, "w") as f:
            f.write(datetime.utcnow().isoformat())
    except OSError as e:
        logging.warning(f"[venue_wiring] manifest alert stamp failed: {e}")
    try:
        from lib.notify import send_text
        send_text(_MANIFEST_ALERT_MSG)
    except Exception as e:
        logging.error(f"[notify-unavailable] ({e}) {_MANIFEST_ALERT_MSG}")


def official_venues(env):
    """Venue ids with keys in .env AND both official libs on disk — and, when
    the UI bind manifest exists, listed in it (see _ui_bound_ids)."""
    allowed = _ui_bound_ids()
    account = os.environ.get("BLAVE_ACCOUNT")
    if allowed is not None and account:
        # an account's process: its own id must be listed — the legacy account's entry does not bind it
        allowed = {venue_of(account)} if account in allowed else set()
    # asked every time: Hyperliquid opens (its connect) and closes while a reconciler is already running
    closed = _NON_AUTO | venue_traits.unverified()
    out = []
    for k in env:
        m = _ENV_KEY_RE.match(k + "=")
        if not m:
            continue
        vid = m.group(1).lower()
        if m.group(1).upper() in _RESERVED_PREFIXES or vid in closed:
            continue
        # DATA_<SOURCE>_* = data-source keys, never a venue
        # (command_listener._DATA_CRED_PREFIX) — even with matching libs on disk
        if m.group(1).upper().startswith("DATA_"):
            continue
        if os.path.isfile(f"lib/account_{venue_of(vid)}.py") and os.path.isfile(f"lib/order_{venue_of(vid)}.py"):
            if allowed is not None and vid not in allowed:
                _manifest_filtered_alert(vid)
                continue
            out.append(vid)
    return sorted(set(out))


def detect_venue(env):
    """The venue this machine trades on, or None. One bound venue is the
    designed case (one portfolio, one account); with several, prefer the one
    portfolio_config routes strategies to, loudly."""
    vids = official_venues(env)
    if not vids:
        return None
    account = os.environ.get("BLAVE_ACCOUNT")
    if account:
        # a process for one exchange account trades that account's venue, nothing picked
        # (its env is the account's view: spec multi-account-per-host v3 §5.2)
        v = venue_of(account)
        return v if v in vids else None
    if len(vids) == 1:
        return vids[0]
    routed = [v for v in (load_portfolio_config().get("exchanges") or {}).values()
              if v in vids]
    pick = max(set(routed), key=routed.count) if routed else vids[0]
    logging.warning(f"[venue_wiring] multiple official venues bound {vids} — using {pick}")
    return pick


_hand_wired_multi_warned = set()


def unknown_routes(exchanges):
    """The strategies in `exchanges` whose route is no exchange id (a hand-edited list, object or number) on a machine
    where it could mean more than one: the bind manifest's exchanges, or without a readable one those with keys in
    .env. Each counts as not routed. With one exchange there is nothing to guess: [], an exit still goes out on it."""
    broken = [str(n) for n, v in (exchanges or {}).items() if v and not isinstance(v, str)]
    if not broken or os.environ.get("BLAVE_ACCOUNT"):   # an account's process trades that account
        return []
    from lib import accounts
    ids = _ui_bound_ids()
    here = {venue_of(i) for i in (accounts.env_accounts(read_env()) if ids is None else ids) if not accounts.asleep(i)}
    return sorted(broken) if len(here) > 1 else []


def venue_guessed(config):
    """The unknown_routes that leave the exchange this machine trades on a guess, else []. A strategy whose route names
    it settles it, except where the whole account is traded (`"self_ledger": false`): the wrong pick there closes
    positions Blave never opened."""
    exchanges = config.get("exchanges") or {}
    unknown = unknown_routes(exchanges)
    if not unknown:
        return []
    from lib.portfolio import own_positions_only
    if not own_positions_only(config):
        return unknown
    pick = hand_wired_venue() or detect_venue(read_env())
    named = {str(exchanges.get(n)).strip().lower() for n in config.get("amounts") or {}}
    return [] if pick in named else unknown


def hand_wired_venue():
    """The hand-wired (TW broker) venue this machine reads and trades on, or
    None: the one the bind manifest lists, else the one a strategy routes to.

    Routing by portfolio_config["exchanges"] alone stranded a bound 統一 / 群益
    machine the moment every strategy was unpicked (amounts {} wipes
    `exchanges`): get_positions fell through to the crypto auto-wire, which
    skips _NON_AUTO, and every round raised "no venue bound" — and the empty
    amounts are exactly what closes the broker's positions, so the read must
    keep going to that broker's snapshot while the manifest still binds it.

    A dormant venue (venue_traits.dormant: 永豐's odd-lot-era keys, no futures bind here) is
    neither: its old manifest id or routing would pull the reconciler off the crypto venue.

    Always a bare venue id (coexist spec §2.2): a process for one exchange account gets its own
    account's venue when that is a TW broker (the manifest, when there is one, lists it by its id or
    its bare venue), else None —
    a Binance account's process never reads or sends to the 永豐 account beside it."""
    # getattr: a half-updated workspace's venue_traits has no dormant()
    dormant = getattr(venue_traits, "dormant", None)
    asleep = dormant(os.getcwd()) if dormant else frozenset()
    account = os.environ.get("BLAVE_ACCOUNT")
    if account:
        v, listed = venue_of(account), _ui_bound_ids()
        # the manifest names a TW broker by its bare id (its rows keep the fixed names): one per machine
        if (not venue_traits.has(venue_of(account), "hand_wired") or v in asleep
                or (listed is not None and account not in listed and v not in listed)):
            return None
        return v
    routed = venue_traits.hand_wired_routed(
        venue_of(v) for v in (load_portfolio_config().get("exchanges") or {}).values()
        if isinstance(v, str) and venue_of(v) not in asleep)   # a hand-edited list / dict must not stop the round: its closes too
    bound = sorted({venue_of(v) for v in (_ui_bound_ids() or ())
                    if venue_traits.has(venue_of(v), "hand_wired") and venue_of(v) not in asleep})
    if not bound or routed in bound:
        return routed
    if len(bound) > 1 and tuple(bound) not in _hand_wired_multi_warned:
        _hand_wired_multi_warned.add(tuple(bound))
        logging.warning(f"[venue_wiring] several TW brokers bound {bound} — using {bound[0]}")
    return bound[0]


_SPOT_QUOTES = ("USDT", "USDC")
try:
    from lib.paper_data import is_tw_stock as _is_tw_stock
except ImportError:  # half-updated workspace (lib/paper_data.py without TW stocks)
    def _is_tw_stock(sym):
        return False


def _spot_base(sym):
    """Base asset of a spot pair. Unknown quote RAISES (audit H1): silently
    valuing it 0 makes actual read 0 forever while the buy path still trades —
    reconcile then re-buys the full target every round until the wallet is
    empty. A loud failure lands in the get_positions error contract and the
    auto-halt wrapper instead."""
    if _is_tw_stock(sym):
        return sym  # a TW share is its own inventory (paper; TWD-quoted)
    for q in _SPOT_QUOTES:
        if sym.endswith(q) and len(sym) > len(q):
            return sym[: -len(q)]
    raise RuntimeError(
        f"unsupported spot quote on {sym} (supported: {'/'.join(_SPOT_QUOTES)}) — "
        f"refusing to trade what cannot be inventory-read"
    )


def _no_venue():
    raise RuntimeError(
        "no officially-supported venue bound (keys + lib/account_*.py + "
        "lib/order_*.py) — for other venues, hand-wire manager/reconciler.py "
        "per references/exchange-connect.md"
    )


def _cid():
    from datetime import timezone
    return "rc" + datetime.now(timezone.utc).strftime("%y%m%d%H%M%S%f")


def _takes_kw(fn, name):
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _spot_unknown(e, vid, sym, order, limit=False):
    """Let a spot order's lib/unconfirmed.OrderOutcomeUnknown be parked when its order can be read again on
    the spot side (`spot`: _parked_spot_row): by the venue's id, or by ours where get_spot_order takes it
    or, a limit order, where the lib finds one (find_spot_limit: Gate.io — a market order, ended
    at once, may never be found that way). Else it keeps no venue: it HALTs — beside a lib/portfolio
    without PARKS_SPOT too, whose park would be looked up on the perp side."""
    from lib import portfolio
    known = e.order_id or e.client_order_id and (
        _takes_kw(getattr(order, "get_spot_order", None), "client_order_id") or limit and hasattr(order, "find_spot_limit"))
    e.spot = bool(known) and getattr(portfolio, "PARKS_SPOT", False)
    e.venue, e.venue_symbol = (vid, sym) if e.spot else (None, None)


def _placing(vid, sym, cid, fn, *args, **kw):
    """fn(*args, **kw), an order call. A lib whose OrderNotConfirmed does not derive from
    lib/unconfirmed.OrderOutcomeUnknown yet would read as a rejection and be sent again
    next round; it is raised as a parkable one with this wiring's ids (spec 4.5)."""
    try:
        return fn(*args, **kw)
    except Exception as e:
        try:
            from lib.unconfirmed import as_outcome_unknown
        except ImportError:
            raise e
        wrapped = as_outcome_unknown(e, vid, sym, cid)
        if wrapped is None:
            raise
        raise wrapped from e


def _cancel_spot_cid(order, env, sym, cid):
    """Cancel a spot limit order by our id, or where the venue lib only finds one by it, by the id it is
    found under — returned as found_order_id, which reads the order once it has ended too."""
    if _takes_kw(order.cancel_spot_order, "client_order_id"):
        return order.cancel_spot_order(env, sym, client_order_id=cid)
    row = order.find_spot_limit(env, sym, cid)
    if not row:
        raise RuntimeError(f"{sym}: no spot order listed under {cid} yet")
    res = order.cancel_spot_order(env, sym, row["order_id"])
    return {**(res if isinstance(res, dict) else {}), "found_order_id": row["order_id"]}


def _placing_spot(vid, sym, cid, order, env, side, **kw):
    """_placing of a spot market order; one of unknown outcome leaves marked for the spot side."""
    try:
        return _placing(vid, sym, cid, order.place_spot_market_order, env, sym, side, client_order_id=cid, **kw)
    except Exception as e:
        if hasattr(e, "parkable"):  # lib/unconfirmed.OrderOutcomeUnknown
            _spot_unknown(e, vid, sym, order)
        raise


# fetch_kline's candles are Binance USDⓈ-M (lib/data.py _BINANCE_KLINES), so for a strategy on
# them Binance's class of a symbol is what it was backtested on. The same ticker can be a
# coin there and a stock swap elsewhere (OKX BB/QNT/ON-USDT-SWAP, Bybit ONUSDT). Which venues
# are compared, on which classes, and whose own bars exempt a strategy: lib/venue_traits
# (instrument_class, binance_name_gate, native_kline).
_BARS_DEFAULT = "binance"
_CLASS_WORDS = {"COIN": "加密幣", "EQUITY": "股票合約", "COMMODITY": "商品合約"}
_CLASS_SETS = {"stock": ("EQUITY",), "coin_stock_commodity": ("COIN", "EQUITY", "COMMODITY")}
# a strategy reading data past lib.data: nothing proves whose bars it is on
_NET_MODULES = frozenset({"requests", "urllib", "urllib3", "http", "httpx", "aiohttp", "ccxt",
                          "websocket", "websockets", "socket"})
_DYNAMIC = frozenset({"__import__", "import_module", "exec", "eval"})
# lib modules a strategy imports that hand it no prices of their own; lib.data's are read by
# fetcher name. Any other lib module (paper_data's prices, report_bricks) proves nothing.
_LIB_OK = frozenset({"data", "runner", "strategy", "exits", "costs", "param_scan", "validation",
                     "notify", "walk_forward", "analysis", "drawings"})
# lib modules that also read files or place orders: only these names of theirs
_LIB_SOME = {"guard": frozenset({"halted", "halted_for", "halt_info", "halt_info_for", "halt_path_for",
                                 "Halted"}),
             "execute": frozenset({"load_state", "save_state", "update_state"})}
_LIB_MODS = _LIB_OK | frozenset(_LIB_SOME)
_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
# strategy-code.md metadata: a URL assigned to one is a credit line, unless anything could read it
_META = frozenset({"DISPLAY_NAME", "DESCRIPTION", "LOGIC", "VERSION_NOTE"})
_INTROSPECT = frozenset({"globals", "vars", "locals", "getattr", "dir", "__dict__", "attrgetter",
                         "getmembers", "getsource", "getsourcelines", "__getattribute__"})
_lib_public_cache = {}
_bars_logged = set()


def _label(vid):
    return venue_traits.get(venue_of(vid), "label") or vid


def _lib_public(mod):
    """Public names lib/<mod>.py itself defines at module level (def, class, assignment) — not
    what it imports (lib.notify's requests, lib.runner's pd), which would read bars unseen.
    Unreadable → empty, so every use of the module proves nothing; that is not cached."""
    if mod in _lib_public_cache:
        return _lib_public_cache[mod]
    names = set()
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{mod}.py"),
                  encoding="utf-8") as fh:
            todo = list(ast.parse(fh.read()).body)
    except (OSError, SyntaxError, ValueError):
        return frozenset()
    while todo:
        st = todo.pop()
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(st.name)
        elif isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (st.targets if isinstance(st, ast.Assign) else [st.target]):
                names |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
        elif isinstance(st, (ast.If, ast.Try, ast.With)):
            todo += st.body + getattr(st, "orelse", []) + getattr(st, "finalbody", [])
            todo += [s for h in getattr(st, "handlers", []) for s in h.body]
    _lib_public_cache[mod] = frozenset(x for x in names if not x.startswith("_"))
    return _lib_public_cache[mod]


def _lib_names(mod):
    """The names of lib/<mod>.py a strategy may use without proving nothing."""
    return _lib_public(mod) if mod in _LIB_OK else _lib_public(mod) & _LIB_SOME.get(mod, frozenset())


def _reads_meta(tree):
    """The file could read a metadata string's value: the name loaded anywhere, as an attribute
    or an import, spelled in a string, or any introspection that reaches names unseen — except
    the template's `run(locals(), …)` with `run` bound only by `from lib.runner import run`."""
    parent, binds = {}, []
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == "run":
            binds.append(n)
        elif isinstance(n, ast.Name) and n.id == "run" and not isinstance(n.ctx, ast.Load):
            binds.append(n)
        elif isinstance(n, ast.arg) and n.arg == "run":
            binds.append(n)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            binds += [n for a in n.names if (a.asname or a.name) == "run" or a.name == "*"]
    run_is_lib = bool(binds) and all(isinstance(b, ast.ImportFrom) and b.module == "lib.runner"
                                     and not b.level and all(a.name != "*" for a in b.names)
                                     for b in binds)
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id == "locals" and run_is_lib:
            call, outer = parent.get(n), parent.get(parent.get(n))
            if (isinstance(call, ast.Call) and call.func is n and not call.args and not call.keywords
                    and isinstance(outer, ast.Call) and isinstance(outer.func, ast.Name)
                    and outer.func.id == "run" and call in outer.args):
                continue
        if isinstance(n, ast.Name) and (n.id in _INTROSPECT or (
                n.id in _META and not isinstance(n.ctx, ast.Store))):
            return True
        if isinstance(n, ast.Attribute) and (n.attr in _META or n.attr in _INTROSPECT):
            return True
        if isinstance(n, (ast.Import, ast.ImportFrom)) and any(
                a.name.rpartition(".")[2] in _META or a.name == "*" for a in n.names):
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and any(m in n.value for m in _META):
            return True
    return False


def _meta_credit(n, parent):
    """`n` is the whole value of a module-level `DESCRIPTION = "…"` (or another _META name)."""
    st = parent.get(n)
    if isinstance(st, ast.Assign):
        targets = st.targets
    elif isinstance(st, ast.AnnAssign):
        targets = [st.target]
    else:
        return False
    return (st.value is n and isinstance(parent.get(st), ast.Module) and len(targets) == 1
            and isinstance(targets[0], ast.Name) and targets[0].id in _META)


def _shadowed(top, folder):
    """`top` is also a package in the strategy's folder or a module at the workspace root: the
    template puts the workspace first on sys.path, so that is what the strategy imports."""
    return (os.path.isdir(os.path.join(folder, top)) or os.path.isfile(f"{top}.py")
            or os.path.isdir(top))


def _installed(top):
    """`top` resolves to the standard library or an installed package — not to code beside the
    workspace (a shared helper folder, an editable install) that kline_venue never read."""
    import site, sys, sysconfig
    if top in getattr(sys, "stdlib_module_names", ()):
        return True
    try:
        import importlib.util
        spec = importlib.util.find_spec(top)
    except Exception:
        return False
    if spec is None:
        return False
    if spec.origin in ("built-in", "frozen"):
        return True
    where = spec.origin if spec.has_location else next(iter(spec.submodule_search_locations or ()), None)
    if not where:
        return False
    paths = sysconfig.get_paths()
    roots = [paths.get(k) for k in ("stdlib", "platstdlib", "purelib", "platlib")]
    roots += list(getattr(site, "getsitepackages", lambda: [])()) + [site.getusersitepackages()]
    # wherever this process found pandas is where the engine installs packages
    roots += [os.path.dirname(os.path.dirname(m.__file__)) for m in (sys.modules.get("pandas"),)
              if m is not None and getattr(m, "__file__", None)]
    where = os.path.normcase(os.path.realpath(where))
    for r in filter(None, roots):
        r = os.path.normcase(os.path.realpath(r))
        try:
            if os.path.commonpath([where, r]) == r:
                return True
        except ValueError:   # Windows: another drive
            continue
    return False


def _proves_nothing(tree, siblings=(), folder=".", meta_ok=False):
    """Why the file can read bars without naming a lib.data fetcher (a short reason; '' when
    nothing found): a network or dynamic import / exec, a URL, an import that is not a
    strategy-side lib module's own public name (_lib_names), a sibling .py (`siblings`, read
    too), the standard library or an installed package, a name the workspace root or a
    subfolder shadows (_shadowed), or a lib module used other than as
    `<module>.<its own public name>` (getattr, a private name, passed along). A URL is no read in
    a docstring, nor — `meta_ok`: no file of the folder can read them (_reads_meta) — as the
    whole value of a module-level DESCRIPTION / LOGIC / VERSION_NOTE / DISPLAY_NAME.

    Known limitation (Wei 2026-11-16: a blacklist, not an allowlist): this catches what the
    templates and references lead to, not every way code can reach data. Measured 2026-11-16,
    each of these beside fetch_okx_kline still passes as the venue's own bars (pinned
    KNOWN_LIMITATION in tests/check_instrument_gate.py; references/exchange-connect.md rule 7):
      1. a local file read: pd.read_csv('tmp/onusdt_binance.csv')
      2. lib.data's public BASE: pd.read_json(BASE + '/kline?…')
      3. fetch_okx_kline.__globals__['_fetch_binance_kline_raw']
      4. sys.modules['lib.data']._fetch_binance_kline_raw
      5. runpy.run_path on a file outside the folder
      6. importlib.util.spec_from_file_location on a file outside the folder"""
    parent, mods, lib_names = {}, {}, set()
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n

    def foreign(top):
        return _shadowed(top, folder) or (top not in siblings and not _installed(top))

    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                top, _, rest = a.name.partition(".")
                if top in _NET_MODULES:
                    return f"imports {a.name}"
                if top == "lib":
                    if rest and rest not in _LIB_MODS:
                        return f"imports {a.name}"
                    if not a.asname:
                        lib_names.add("lib")
                    elif rest:
                        mods[a.asname] = rest
                    else:
                        lib_names.add(a.asname)
                elif foreign(top):
                    return f"imports {a.name} from outside its folder"
        elif isinstance(n, ast.ImportFrom):
            top, _, rest = (n.module or "").partition(".")
            if n.level:
                return "a relative import"   # reaches files kline_venue did not read
            if top in _NET_MODULES:
                return f"imports {n.module}"
            if top == "lib":
                if not rest:
                    bad = [a.name for a in n.names if a.name not in _LIB_MODS]
                    if bad:
                        return f"imports lib.{bad[0]}"
                    mods.update({a.asname or a.name: a.name for a in n.names})
                else:
                    bad = [a.name for a in n.names if rest not in _LIB_MODS or a.name not in _lib_names(rest)]
                    if bad:
                        return f"imports {bad[0]} from {n.module}"
            elif foreign(top):
                return f"imports {n.module} from outside its folder"
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and _URL_RE.search(n.value):
            if not (isinstance(parent.get(n), ast.Expr) or (meta_ok and _meta_credit(n, parent))):
                return "a URL"
        # a bare name only: df.eval(...) is pandas, not exec
        elif (isinstance(n, ast.Name) and n.id in _DYNAMIC) or (
                isinstance(n, ast.Attribute) and n.attr == "import_module"):
            return f"uses {getattr(n, 'id', None) or n.attr}"
    for n in ast.walk(tree):
        if not isinstance(n, ast.Name):
            continue
        up = parent.get(n)
        if n.id in lib_names:
            if not (isinstance(up, ast.Attribute) and up.attr in _LIB_MODS):
                return f"uses {n.id} other than lib.<module>"
            mod, n, up = up.attr, up, parent.get(up)
        elif n.id in mods:
            mod = mods[n.id]
        else:
            continue
        if not (isinstance(up, ast.Attribute) and up.value is n and up.attr in _lib_names(mod)):
            return f"uses lib.{mod} other than by a public name"
    return ""


def _log_bars_default(found, native, per_file, own, why):
    """One warning per distinct cause: the folder names a venue's own fetcher yet is compared
    with Binance — the files and names that made it so (a leftover scan.py on fetch_kline)."""
    try:
        nat = set(native)
        blame = [f"{p}: {', '.join(sorted(n - nat))}" for p, n in per_file if n - nat]
        if not blame and not why and not own:   # only native fetchers, of two venues
            blame = [f"{p}: {', '.join(sorted(n))}" for p, n in per_file if n]
        blame += [f"defines its own {x}" for x in sorted(own)] + why
        line = "; ".join(blame)
        if line in _bars_logged:
            return
        _bars_logged.add(line)
        logging.warning(f"[venue_wiring] strategy bars taken as {_BARS_DEFAULT}, though "
                        f"{', '.join(sorted(found & nat))} is used — {line}. Every .py in the "
                        f"strategy folder must read only the venue's own bars, or be deleted")
    except Exception:
        pass


def kline_venue(contributors):
    """The venue whose own bars every strategy behind an order reads ('okx' / 'bingx': its
    venue_traits native_kline), else 'binance'. Only on proof: every contributor's folder
    read and parsed, and every fetch_* name in every .py of it (comments aside, strings
    included) one venue's native fetcher. A function the folder itself defines (the
    template's fetch_data, a helper) is not a fetcher — its body is read like the rest —
    unless it reuses a lib.data fetcher's name. No contributors, anything unreadable, a mix,
    any other fetch_* name (a Blave alpha aligns to fetch_kline bars), or a file that could read
    bars some other way (_proves_nothing: an import from outside the folder that is not a
    strategy-side lib module's own public name, the standard library or an installed package,
    or one the workspace shadows; a lib module reached through getattr or a private name; a
    URL; a network or dynamic import) → 'binance', the comparison the gate
    always made. A wrong 'binance' refuses an entry; a wrong native verdict would buy a
    contract never backtested. A folder naming a native fetcher that still ends on 'binance'
    logs which file and why (_log_bars_default)."""
    names = {str(c.get("strategy")) for c in contributors or () if isinstance(c, dict) and c.get("strategy")}
    if not names:
        return _BARS_DEFAULT
    native = {venue_traits.get(venue_of(v), "native_kline"): v for v in venue_traits.TRAITS
              if venue_traits.get(venue_of(v), "native_kline")}
    srcs, local, why = [], set(), []
    try:
        from lib.portfolio import _named_fetchers
        for name in sorted(names):
            folder = os.path.join("strategies", name)
            files = sorted(f for f in os.listdir(folder) if f.endswith(".py"))
            if not files:
                return _BARS_DEFAULT
            siblings = {f[:-3] for f in files}
            trees = []
            for f in files:
                with open(os.path.join(folder, f), encoding="utf-8") as fh:
                    srcs.append((f"{name}/{f}", fh.read()))
                trees.append(ast.parse(srcs[-1][1]))
            meta_ok = not any(_reads_meta(t) for t in trees)
            for f, tree in zip(files, trees):
                reason = _proves_nothing(tree, siblings, folder, meta_ok)
                if reason:
                    why.append(f"{name}/{f}: {reason}")
                local |= {n.name for n in ast.walk(tree)
                          if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        found = _named_fetchers([s for _, s in srcs])
        per_file = [(p, _named_fetchers([s]) & found) for p, s in srcs]
    except Exception:
        return _BARS_DEFAULT
    own = local & set(native)   # its own fetch_okx_kline is not OKX's bars
    venues = {native.get(n) for n in found}
    if not why and not own and len(venues) == 1 and None not in venues:
        return venues.pop()
    if found & set(native):
        _log_bars_default(found, native, per_file, own, why)
    return _BARS_DEFAULT


_BINANCE_MULTIPLES = ("1000", "10000", "1000000", "1M")


def _binance_lists_none_of(sym):
    """Truthy only when Binance's list was read and `sym` is not in it (unreadable → False):
    the name Binance lists the coin under at a multiple (1000PEPEUSDT for PEPEUSDT), else True."""
    try:
        from lib import stock_perps
    except ImportError:
        return False
    rows = stock_perps.binance_rows()
    if rows is None or sym in rows:
        return False
    return next((p + sym for p in _BINANCE_MULTIPLES if p + sym in rows), True)


def _class_family(t):
    """Binance underlyingType → COIN / EQUITY (any *_EQUITY) / COMMODITY; None when unknown or
    another class (INDEX, FX, PREMARKET): those are not compared."""
    t = str(t or "").upper()
    if t in ("COIN", "COMMODITY"):
        return t
    return "EQUITY" if t.endswith("EQUITY") else None


def _binance_class(sym):
    try:
        from lib import stock_perps
    except ImportError:
        return None
    return stock_perps.binance_class(sym)


def _class_clash(sym, vid, venue_cls, binance_cls):
    return RuntimeError(f"交易所上的 {sym}（{_label(vid)}）是{_CLASS_WORDS[venue_cls]}，"
                        f"策略的 K 線（Binance {sym}）是{_CLASS_WORDS[binance_cls]}，不是同一種合約，已擋下")


def _binance_mark(sym):
    """Binance USDT-M mark price of `sym`, None when it cannot be read."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={sym}", timeout=5) as r:
            px = float(json.loads(r.read().decode("utf-8"))["markPrice"])
    except Exception:
        return None
    return px if px > 0 else None


def _price_gate(env, vid, sym, band):
    """Refuse an entry whose venue mark is more than `band` (a fraction) from Binance's (spec hyperliquid §4.2)."""
    ref = _binance_mark(sym)
    if not ref:
        logging.warning(f"[venue_wiring] {sym}: Binance mark unreadable — price vs Binance unchecked on {vid}")
        return
    try:
        mine = importlib.import_module(f"lib.order_{venue_of(vid)}").get_mark_price(env, sym)
    except Exception as e:
        logging.warning(f"[venue_wiring] {sym}: price vs Binance unchecked on {vid} ({e})")
        return
    if not mine:
        return
    gap = abs(float(mine) / ref - 1)
    if gap > band:
        try:
            from lib import reject_token
            tag = lambda m: reject_token.tag(reject_token.SYMBOL_UNAVAILABLE, m)
        except ImportError:
            tag = lambda m: m
        raise RuntimeError(tag(f"交易所上的 {sym}（{_label(vid)}）價格 {float(mine):g} 跟 Binance {ref:g} 差 {gap:.1%}，"
                               f"超過 {band:.0%}，可能不是同一個幣或單位不同（例如 1000 倍），已擋下進場"))


def route_gate(symbol, exchange, reduce_only=False, contributors=None, venue=None):
    """Refuse an ENTRY whose routing label names a venue that is not bound here. The label goes
    stale when a rebind could not clear the routes (a full disk, a locked file, a crash between
    the keys and the config): the amounts were set for the previous account — often paper — and
    must not open on the one bound now. A close always passes, on the bound venue: a machine
    already running with a stale label must still get out of what it holds. No label = follows
    the bound venue; a label that is bound too is auto_place_order's two-venue refusal. The
    label is compared whole, never split at `__aN`: a save does not write an account id there.
    Strategies on one symbol go out as one order under the first one's label, so an entry is
    judged on the route of every one of `contributors` too. `venue` = where the order goes when
    detect_venue cannot say: a TW broker, sent by the reconciler's own block."""
    routes = [exchange]
    if contributors and not reduce_only:
        saved = load_portfolio_config().get("exchanges") or {}
        routes += [saved.get(c.get("strategy")) for c in contributors if isinstance(c, dict)]
    labels = {}   # label -> its route is no text (hand-edited): never printed
    for r in routes:
        x = str(r or "").strip().lower()
        if x:
            labels.setdefault(x, not isinstance(r, str))
    if not labels:
        return
    env = read_env()
    vid = venue or detect_venue(env)
    if vid is None:
        return
    bound = {vid, *official_venues(env)}
    label = next((x for x, broken in labels.items() if broken or x not in bound), None)
    if label is None:
        return
    if reduce_only:
        logging.warning(f"[venue_wiring] {symbol}: routing label {label!r} is not a bound "
                        f"official venue — closing on {vid}")
        return
    old = "模擬帳戶" if label == "paper" else _label(label)
    wrong, fix = (("交易所設定壞了", "請 agent 處理。") if labels[label] else   # a save is refused (BAD_ROUTE) until it is gone
                  (f"下單設定還指到 {old}", "到策略組合確認金額，存一次就恢復。"))
    raise RuntimeError(f"{split_key(symbol)[0]} 的{wrong}，現在連接的是 {_label(vid)}。"
                       f"先不進新倉，出場照常。{fix}")


def instrument_gate(symbol, reduce_only=False, contributors=None):
    """Refuse an ENTRY when the venue's contract is not the kind of instrument the strategy's
    Binance bars were. The venue's venue_traits row decides: instrument_class names the
    classes its rules' "category" reports (OKX coin / stock / commodity; Gate.io, Bybit,
    Bitget a stock), each compared with Binance's and any two that differ refused; a
    contract with no such category falls back to its "equity" flag (a coin where Binance has
    a US stock is refused). binance_name_gate also refuses a ticker Binance does not list
    (OKX PEPEUSDT is per coin, Binance's bars are 1000PEPEUSDT). A venue whose row
    has no instrument_class is not compared, nor is a strategy on the venue's own bars
    (kline_venue). binance_price_band (Hyperliquid): the venue's mark more than that fraction away
    from Binance's refuses the entry too — a same-name other coin or a 1000× unit. The name and price
    checks run whether or not the row has an instrument_class. Closes always pass (a position bought
    before this gate must still be able to leave). Either side unreadable → allowed and logged: a
    public endpoint blinking must not stop every entry."""
    sym, market = split_key(symbol)
    if reduce_only or market == "spot":
        return
    env = read_env()
    vid = detect_venue(env)
    klass = venue_traits.get(venue_of(vid), "instrument_class")
    name_gate = venue_traits.get(venue_of(vid), "binance_name_gate")
    band = venue_traits.get(venue_of(vid), "binance_price_band")
    if klass not in _CLASS_SETS and not name_gate and not band:
        return  # why this venue is not compared is in its venue_traits row
    if kline_venue(contributors) == vid:
        return
    binance = _binance_class(sym)
    unlisted = binance is None and name_gate and _binance_lists_none_of(sym)
    if unlisted:
        # the Binance bars are under another name: a multiple (1000PEPEUSDT for PEPE) or
        # another instrument
        only = f"只有 {unlisted}，" if isinstance(unlisted, str) else ""
        raise RuntimeError(f"交易所上的 {sym}（{_label(vid)}）在 Binance 沒有同名合約，{only}"
                           f"已擋下。請 agent 改用 {_label(vid)} 的 K 線重跑回測")
    if band:
        _price_gate(env, vid, sym, float(band))
    if klass not in _CLASS_SETS:
        return
    try:
        rules = importlib.import_module(f"lib.order_{venue_of(vid)}").get_contract_rules(env, sym)
    except Exception as e:
        logging.warning(f"[venue_wiring] {symbol}: instrument class unchecked on {vid} ({e})")
        return
    equity, venue_cls = rules.get("equity"), rules.get("category")
    if venue_cls in _CLASS_SETS[klass]:
        fam = _class_family(binance)
        if fam is None:
            logging.warning(f"[venue_wiring] {symbol}: Binance class {binance!r} not compared — allowed")
        elif fam != venue_cls:
            raise _class_clash(sym, vid, venue_cls, fam)
        return
    if not equity:
        if equity is None:
            logging.warning(f"[venue_wiring] {symbol}: {vid} gave no instrument class — allowed")
        elif binance == "EQUITY":
            raise _class_clash(sym, vid, "COIN", "EQUITY")
        return
    if binance is None:
        logging.warning(f"[venue_wiring] {symbol}: stock swap on {vid}, Binance class "
                        f"unknown — allowed")
        return
    if binance == "COIN":
        raise _class_clash(sym, vid, "EQUITY", "COIN")


def paused_symbols(keys):
    """Keys the auto-wired venue forbids opening right now (order_<vid>.session_open → False;
    only BingX has one: status 25, FORBIDDEN_TO_OPEN — reduces and closes still go out).
    Measured 2026-10-19/20: Binance, Bybit, OKX, Gate.io and BingX
    stock perps all trade 24/7 — Binance's /fapi/v1/tradingSchedule NO_TRADING is the
    underlying market's calendar (NVDAUSDT printed 4h bars all weekend inside it), so no venue
    gets a weekend hold: the strategy's own candles have those bars. Unreadable → not held."""
    env = read_env()
    vid = detect_venue(env)
    fn = getattr(importlib.import_module(f"lib.order_{venue_of(vid)}"), "session_open", None) if vid else None
    out = set()
    for k in keys if fn else ():
        sym, market = split_key(k)
        if market == "spot":
            continue
        try:
            if not fn(env, sym):
                out.add(k)
        except Exception as e:
            logging.warning(f"[venue_wiring] {k}: {vid} session unreadable ({e}) — not held")
    return out


# {key: (the size auto_get_positions answered, signed quantity)} of the last read: the quantity behind a value, without
# another call (lib.portfolio._account_qty; it takes a row only when the value is still the round's)
READ_QTY = {}


def auto_get_positions():
    """Reconciler get_positions: swap positions (plain keys, USD value) +
    spot inventory for spot-scoped symbols ("SYMBOL@spot" keys) when the
    venue's order lib ships a spot layer. Errors PROPAGATE — the template's
    error contract (an empty dict would read as flat and re-buy the whole
    target on link recovery)."""
    env = read_env()
    vid = detect_venue(env)
    if vid is None:
        _no_venue()
    acct = importlib.import_module(f"lib.account_{venue_of(vid)}")
    order = importlib.import_module(f"lib.order_{venue_of(vid)}")

    # net same-symbol rows (audit M3): hedge-mode accounts can report a long
    # AND a short row for one symbol — clobbering keeps only the last and the
    # reconciler then trades against a wrong actual. The reconciler's own
    # orders never create dual-side positions, but user-opened ones exist.
    net, contracts, base = {}, set(), {}
    READ_QTY.clear()
    positions = acct.get_positions(env)
    if hasattr(order, "sweep_orphan_stops"):
        # a venue that keeps a leg's stops after the position is gone (StockCoin):
        # cancel them every round, before they close the next position on that leg
        try:
            order.sweep_orphan_stops(env, positions)
        except Exception as e:
            logging.warning(f"[venue_wiring] {vid}: orphan stop sweep failed ({e})")
    rows = (positions.items() if isinstance(positions, dict)
            else ((p["symbol"], p) for p in positions))
    for sym, p in rows:
        p = p or {}
        if p.get("unit") == "contracts":
            # a paper contract position: size is already LOTS, the unit
            # compute_diff's native-unit path diffs in — never × mark
            usd = p.get("size", 0)
            contracts.add(str(sym))
        else:
            usd = p.get("size", 0) if isinstance(positions, dict) \
                else p["size"] * p["mark_price"]
        signed = usd if p.get("side") == "long" else -usd if p.get("side") == "short" else 0
        net[str(sym)] = net.get(str(sym), 0) + signed
        if isinstance(positions, list):
            base[str(sym)] = base.get(str(sym), 0.0) + (float(p.get("size") or 0) * _sign_of(p.get("side")))
    out = {}
    for sym, v in net.items():
        out[sym] = {"side": "long" if v > 0 else ("short" if v < 0 else None),
                    "size": abs(v)}
        if sym in contracts:
            out[sym]["unit"] = "contracts"
        if sym in base:
            READ_QTY[sym.replace("-", "").upper()] = (out[sym]["size"], base[sym])

    if hasattr(order, "get_spot_balances"):
        balances = None

        def _inv_value(sym):
            nonlocal balances
            base = _spot_base(sym)  # unknown quote raises — see _spot_base
            if balances is None:
                balances = order.get_spot_balances(env)
            amt = balances.get(base, 0.0)
            return amt * order.get_spot_price(env, sym) if amt else 0.0

        for sym, size in spot_scope(_inv_value).items():
            out[market_key(sym, "spot")] = {"side": "long" if size else None, "size": size}
            READ_QTY[market_key(sym, "spot")] = (size, float(balances.get(_spot_base(sym), 0.0)) if balances is not None else 0.0)
    return out


def _sign_of(side):
    return 1 if side == "long" else -1 if side == "short" else 0


def _lot_base(order, env, sym, rules=None):
    """One qty step in BASE units, across both rules dialects: new libs return
    'step' (+contract_value); the older bingx lib returns qty_precision
    (decimal places, contract_value 1). `rules` skips the read when the caller
    already holds them."""
    r = rules if rules is not None else order.get_contract_rules(env, sym)
    step = r.get("step")
    if step is None and "qty_precision" in r:
        step = 10 ** -int(r["qty_precision"])
    return float(step or 0) * float(r.get("contract_value") or 1)


def _reduce_qty(env, vid, order, sym, direction, qty):
    """Reduce legs CEIL to a whole lot and cap at the actual position — the
    USD diff was computed at the snapshot's mark, so a full close converts to
    fractionally under the position's lot count and flooring strands one lot
    below the reconcile threshold forever (measured: closing 0.04 ct became
    0.03 ct, $6.4 residual). Ceiling is only safe WITH the cap, so when the
    position can't be read the qty is returned un-ceiled (floor path — dust
    possible, oversell impossible).

    self_ledger EXCEPTION (measured live 2026-08-20 on uid 29026): with
    portfolio_config["self_ledger"] on, the account position is NOT all the
    bot's — the cap includes the user's own manual holding in the same symbol
    and direction, so ceiling eats one lot step out of the MANUAL position
    (closing the bot's 0.017 ETH ceiled to 0.018, selling $2.25 of the user's
    coins — the exact touch self_ledger exists to prevent). Reduce legs FLOOR
    in that mode.

    Under self_ledger this function now only sizes LEGACY rows (a book with no
    quantity — lib.portfolio.ledger_book); everything else goes through
    _book_reduce_qty. Flooring never made "cannot sell what it doesn't own"
    true: `qty` here is USD ÷ the CURRENT mark, so a close below the entry
    price asks for more than was bought and the cap is the whole account
    (measured 2026-09-21 on paper: bought 0.01, sold 0.012 out of a 0.03
    account). A legacy row keeps that exposure until it is first flat."""
    try:
        acct = importlib.import_module(f"lib.account_{venue_of(vid)}")
        positions = acct.get_positions(env)
        held = 0.0
        if isinstance(positions, list):  # list contract: size is BASE units.
            # dict contract carries USD — no base cap possible, held stays 0.
            # SUM matching rows (audit M3): hedge accounts can split a side.
            for p in positions:
                if p["symbol"] == sym and p.get("side") == direction:
                    held += p["size"]
        lot = _lot_base(order, env, sym)
        if held and lot > 0:
            if _own_only():
                return min(math.floor(qty / lot + 1e-9) * lot, held)
            return min(math.ceil(qty / lot - 1e-9) * lot, held)
    except Exception as e:
        logging.warning(f"[venue_wiring] reduce ceil/cap skipped ({e}) — floor path")
    return qty


def _held_base(env, vid, sym, direction):
    """Base units the ACCOUNT holds on that side of `sym`, or None when that
    cannot be known (failed read, or the dict contract, which carries USD)."""
    try:
        acct = importlib.import_module(f"lib.account_{venue_of(vid)}")
        positions = acct.get_positions(env)
        if not isinstance(positions, list):
            return None
        return float(sum(p["size"] for p in positions
                         if p["symbol"] == sym and p.get("side") == direction))
    except Exception as e:
        logging.warning(f"[venue_wiring] {sym}: account position unreadable ({e})")
        return None



_NET_MODES = ("oneway", "net_mode", "single")


def _net_position_mode(order, vid, env, sym):
    """True when the venue keeps ONE net position per symbol (one-way / net
    mode), False in hedge mode, None when it can't be told. Binance / BingX
    ('oneway'), OKX ('net_mode') and Gate.io ('single') answer through
    get_position_mode; Bybit tells from the symbol's position rows; paper
    always nets."""
    try:
        if vid == "paper":
            return True
        if hasattr(order, "get_position_mode"):
            return order.get_position_mode(env) in _NET_MODES
        if hasattr(order, "_position_mode") and hasattr(order, "_position_rows"):
            return order._position_mode(order._position_rows(env, sym)) == 0
    except Exception as e:
        logging.warning(f"[venue_wiring] {sym}: position mode unreadable ({e})")
    return None


def _netted_room(env, vid, order, sym, direction):
    """Base qty the account holds on the OTHER side of an entry about to go
    out on a one-way account (0 on hedge / unknown / nothing there)."""
    other = "short" if direction == "long" else "long"
    opp = _held_base(env, vid, sym, other)
    if not opp or _net_position_mode(order, vid, env, sym) is not True:
        return 0.0
    return float(opp)


def _netted_exit(env, vid, order, sym, direction, signed_diff, row, sold=0.0, key=None,
                 source="reconcile"):
    """Undo what the bot's entries netted into the user's opposite position on
    a one-way account: a PLAIN order (no reduce-only side exists to reduce) of
    at most the book's recorded netted quantity (_netted_room at entry), so the
    user's own position is exactly restored. Only when the account shows none
    of the bot's side and some of the other, the venue nets (one-way), the book
    recorded a netted amount, and two reads in a row agree (_account_short) —
    a user who closed the bot's position by hand and opened their own opposite
    one looks the same on ONE read but has no recorded netted amount, and gets
    the reduce-only path (confirmed write-off) instead.
    None = not this case; False = nothing to send yet (first read, or dust)."""
    netted = float(row.get("netted") or 0.0)
    if not row.get("owned") or netted <= 0:
        return None
    other = "short" if direction == "long" else "long"
    same = _held_base(env, vid, sym, direction)
    if same is None or same > 0:
        return None
    opp = _held_base(env, vid, sym, other)
    if not opp or _net_position_mode(order, vid, env, sym) is not True:
        return None
    if not _account_short(key or sym, True):
        logging.info(f"[venue_wiring] {sym}: the bot's {direction} reads as netted into the "
                     f"account's {other} — confirmed on the next read before undoing it")
        return False
    owned = max(0.0, row["owned"] - sold)
    want = owned if row["full"] else min(abs(signed_diff) / row["unit_cost"], owned)
    want = min(want, netted, float(opp))
    lot = _lot_base(order, env, sym)
    if lot > 0:
        want = float(f"{math.floor(want / lot + 1e-9) * lot:.12g}")
    if want <= 0:
        return False
    logging.warning(f"[venue_wiring] {sym}: the bot's {direction} {want:g} was netted into the "
                    f"account's {other} — exiting with a plain {other} order so the user's "
                    f"position is restored")
    from lib import guard
    with guard.netted_restore(sym, other, want, source):
        try:
            cid = _cid()
            result = _placing(vid, sym, cid, order.place_market_order, env, sym, other, want,
                              client_order_id=cid, reduce_only=False)
        except Exception as e:
            if hasattr(e, "parkable"):  # lib/unconfirmed.OrderOutcomeUnknown: booked as a netted exit
                e.netted_exit = True
            raise
    if result is False:
        return False
    _account_short(key or sym, False)
    placed = dict(result)
    placed["exchange"] = vid
    placed["unit_cost"] = row["unit_cost"]
    placed["netted_exit"] = True
    return placed


def _own_only():
    """lib.portfolio.own_positions_only, or the bare flag beside a lib.portfolio
    from before it (lib files can land on a machine one at a time)."""
    from lib import portfolio
    cfg = portfolio.load_portfolio_config()
    own = getattr(portfolio, "own_positions_only", None)
    return own(cfg) if own else bool(cfg.get("self_ledger"))

def _book_row(symbol, signed_diff):
    """self_ledger only: what the bot's own book says about the position a
    REDUCE leg of `signed_diff` is closing — None when self_ledger is off (the
    caller then sizes exactly as it always has). Read here rather than threaded
    down from reconcile: a TWAP slice or a chase re-post is sized long after
    reconcile returned, and manager/reconciler.py is a file users hand-edit —
    a new argument through it would silently not arrive on those machines.

    {'owned': base units the bot holds on the side being closed (0 = none),
     'unit_cost': USD of cost per base unit — the rate a reduce leg's USD
         converts at. NOT the mark: that conversion is what stranded or
         oversold every close away from the entry price. A proportional
         reduce leaves it unchanged, so every slice of one execution converts
         at the same rate even though the book is only written at the end,
     'full': this leg takes the book to flat,
     'legacy': the row has no usable quantity — size it the old way}"""
    try:
        if not _own_only():
            return None
        # files reach a machine one at a time: a lib.portfolio from before the
        # quantity book has no ledger_book, and its book is sized the old way
        from lib.portfolio import ledger_book
    except Exception as e:
        logging.warning(f"[venue_wiring] {symbol}: book unavailable ({e}) — sized at the mark")
        return None
    r = ledger_book().get(symbol)
    # a reduce leg closes the side OPPOSITE to its own sign
    if not r or r["cost"] * signed_diff >= 0:
        return {"owned": 0.0, "unit_cost": None, "full": True, "legacy": False}
    full = abs(signed_diff) >= abs(r["cost"]) * (1 - 1e-9)
    if r["legacy"]:
        return {"owned": None, "unit_cost": None, "full": full, "legacy": True}
    return {"owned": abs(r["qty"]), "unit_cost": abs(r["cost"]) / abs(r["qty"]),
            "full": full, "legacy": False, "netted": float(r.get("netted") or 0.0)}


_SPOT_LEGACY_SAID = set()


def _spot_legacy_refused(symbol, vid):
    """A spot sell against a book row with no quantity is not sent. The wallet
    is one pool of the bot's and the user's coins; USD ÷ today's price is not
    the bot's coins (below its entry it is more), and spot has no reduce-only
    side to stop at the bot's share. The reconciler writes such a row off when
    it builds the book (lib.portfolio.reconcile) — this is the backstop for an
    execution already under way; said once per symbol, order_errors keeps 5."""
    msg = ("spot sell skipped: the bot's share of this coin has no recorded quantity, so "
           "it can't be told from yours — sell the bot's part yourself, or reseed the book "
           "(references/manager.md § self_ledger)")
    logging.error(f"[venue_wiring] {symbol}: {msg}")
    if symbol in _SPOT_LEGACY_SAID:
        return False
    _SPOT_LEGACY_SAID.add(symbol)
    try:
        from lib.portfolio import _record_order_error
        _record_order_error(symbol, vid, msg)
    except Exception:
        pass
    return False


def _account_short(symbol, short):
    """lib.portfolio.note_account_short: True only once a read showing the
    account short of the book is CONFIRMED by a second one. Anything less
    (incl. a lib.portfolio without it) is "not known" — the leg is then sized
    and sent as if the read had not happened, never written off."""
    try:
        from lib.portfolio import note_account_short
        return note_account_short(symbol, short)
    except Exception as e:
        logging.warning(f"[venue_wiring] {symbol}: short-read bookkeeping failed ({e})")
        return False


def _book_reduce_qty(env, vid, order, sym, direction, usd, row, sold=0.0, key=None):
    """(qty, held, lot, confirmed) for a self_ledger reduce leg on a quantity row.

    The share of the book this leg closes, in the bot's own units: usd ÷
    unit_cost, the whole `owned` on a full close. ROUNDED to the nearest lot
    (flooring leaves a 0.5–1 lot remainder that passes the half-lot reduce
    gate and then floors to nothing, every round) and capped at
    min(owned, account) floored to a lot: never more than the bot bought, and
    never more than is there. `sold` = base already closed by earlier slices
    of the same execution, which the book does not show until it finishes.

    An account read SHORT of the book is only believed once confirmed
    (`confirmed`, _account_short). Until then an empty read is treated like a
    failed one — the reduce-only order goes out at the book's quantity and the
    venue, which knows, fills or refuses it (what _reduce_qty has always done
    with a position it could not find). A non-empty short read still caps the
    order: selling less than asked is safe whichever side is wrong."""
    owned = max(0.0, row["owned"] - sold)
    qty = owned if row["full"] else min(abs(usd) / row["unit_cost"], owned)
    lot = 0.0
    try:
        lot = _lot_base(order, env, sym)
    except Exception as e:
        logging.warning(f"[venue_wiring] {sym}: lot size unavailable ({e}) — unrounded")
    if lot > 0 and math.floor(qty / lot + 0.5) == 0 and not row["full"]:
        return 0.0, None, lot, False  # rounds to nothing: no account read to learn that
    held = _held_base(env, vid, sym, direction)
    confirmed = False
    if held is not None and owned > 0:
        confirmed = _account_short(key or sym, held < owned * (1 - 1e-9))
        if held <= 0 and not confirmed:
            held = None
    cap = owned if held is None else min(owned, held)
    if lot > 0:
        qty = min(math.floor(qty / lot + 0.5), math.floor(cap / lot + 1e-9)) * lot
    else:
        qty = min(qty, cap)
    return qty, held, lot, confirmed


def _book_writeoff(row, qty, held, lot, executed, sold=0.0, confirmed=False):
    """Why the book should be zeroed after this close, or None. Only on a full
    close, and only for a remainder that can never be sold — a partial fill
    leaves a real position behind and must be retried, not forgotten. The two
    reasons that rest on an account read need it `confirmed` (_account_short)."""
    if not row["full"]:
        return None
    owned = max(0.0, row["owned"] - sold)
    rest = owned - executed
    if rest <= max(1e-12, 1e-9 * owned):
        return None
    if confirmed and held is not None and held <= 0:
        return "account holds none of it"
    if executed < qty * (1 - 1e-9):
        return None if qty > 0 else "below one lot"
    if lot > 0 and rest < lot * (1 - 1e-9):
        return "remainder below one lot"
    if confirmed and held is not None and held < owned:
        return "account held less than the book"
    return None


def auto_position_qty():
    """{symbol: signed BASE quantity} of the account's swap positions, netted
    per symbol — the quantity twin of auto_get_positions (which answers in
    USD at the mark). For seed_ledger --absorb, and for comparing the account
    with lib.portfolio.ledger_positions()[sym]['qty'] without a price in
    between. None when the venue's account lib answers in the dict (USD)
    contract: there is no quantity to read."""
    env = read_env()
    vid = detect_venue(env)
    if vid is None:
        _no_venue()
    positions = importlib.import_module(f"lib.account_{venue_of(vid)}").get_positions(env)
    if not isinstance(positions, list):
        return None
    out = {}
    for p in positions:
        sign = 1 if p.get("side") == "long" else -1 if p.get("side") == "short" else 0
        sym = str(p["symbol"]).replace("-", "").upper()
        out[sym] = out.get(sym, 0.0) + sign * float(p["size"])
    return out


def _entry_qty(order, env, sym, qty):
    """Entry legs ROUND to the nearest whole lot — the mirror of _reduce_qty's
    ceil on the close side.

    Flooring (what every order lib's format_qty does) strands the sub-lot
    remainder forever whenever an allocation is only a few lots wide. Measured
    live 2026-09-08 (uid 32321): $289 on BTC perps is 3.7 lots of ~$78, so a
    $227 target floored to 0.002 BTC ($157) and left a $70 residual — above
    reconcile's $10 THRESHOLD, below the venue's min qty. Every round
    re-dispatched an order the venue could never accept, and the gap could not
    shrink: the next fillable size is a whole $78 lot away. Rounding lands the
    position on the NEAREST grid point instead, so the leftover is at most half
    a lot — which is NOT inside a flat THRESHOLD of 10 on its own (half a BTC
    lot is ~$39: left there, the next round sells a whole lot back and the one
    after that buys it again). What converges it is the per-symbol ENTRY gate:
    manager/reconciler._symbol_threshold gates entries at the venue's own
    minimum, so a leftover under one lot is not bought back; and the REDUCE
    gate at half a lot, so an over-target under that is not ceil-sold either
    (never a whole lot — a close must never be gated out).

    math.floor(x + 0.5), not round() — Python rounds a .5 tie to even. Same
    round-half-up reconciler._capital_place_order has always used for capital
    lots; this brings crypto in line. A failed rules read returns qty untouched
    (the order lib then floors as before — understate, never overshoot)."""
    try:
        lot = _lot_base(order, env, sym)
        if lot > 0:
            return math.floor(qty / lot + 0.5) * lot
    except Exception as e:
        logging.warning(f"[venue_wiring] entry lot rounding skipped ({e}) — floor path")
    return qty


_TERMINAL_FILLED = {"filled"}
# every venue's own terminal-dead states must be here — a missing one makes the
# chase loop treat a dead order as open and idle out its whole window
# (expired_in_match = Binance STP, failed = BingX, mmp_canceled = OKX)
_TERMINAL_GONE = {"canceled", "cancelled", "rejected", "expired",
                  "expired_in_match", "failed", "mmp_canceled"}


def _norm_status(raw):
    s = str(raw or "").lower()
    if s in _TERMINAL_FILLED:
        return "filled"
    if s in _TERMINAL_GONE:
        return "canceled"
    if s == "post_only_rejected":
        return "post_only_rejected"
    return "open"


def auto_limit_toolkit(symbol, reduce_only=False):
    """Limit-layer toolkit for the chase executor (lib.execute), or None when
    the bound venue does not ship the limit layer — the caller then falls back
    to a market order, loudly.

    All quantities are the reconciler's USD terms; conversion to base qty
    happens here at the caller-supplied limit price. Returned callables:
      bbo()                    -> (bid, ask) floats
      place(usd, price, cid)   -> {'order_id', ...} | {'status':'post_only_rejected'}
                                  | False (below venue minimum). Always post-only.
      status(order_id)         -> {'status': open|filled|canceled|post_only_rejected,
                                   'orig_qty','executed_qty','avg_price'} (base qty)
      cancel(order_id)         -> best-effort; "already filled/gone" must not raise
    `usd` is UNSIGNED — direction is fixed at toolkit build time from the leg's
    signed_diff sign (chase never flips a leg mid-flight; a flipped target stops
    the execution instead).
    """
    env = read_env()
    vid = detect_venue(env)
    if vid is None:
        _no_venue()
    order = importlib.import_module(f"lib.order_{venue_of(vid)}")
    sym, market = split_key(symbol)

    if market == "spot":
        need = ("place_spot_limit_order", "cancel_spot_order",
                "get_spot_order", "get_spot_bbo", "get_spot_balances")
        if not all(hasattr(order, n) for n in need):
            return None

        def _place(usd, price, cid, _buy, sold=0.0):
            base_qty = abs(usd) / price
            if not _buy:
                held = order.get_spot_balances(env).get(_spot_base(sym), 0.0)
                base_qty = min(base_qty, held)
                row = _book_row(symbol, -abs(usd))
                if row is not None and row["legacy"]:
                    return _spot_legacy_refused(symbol, vid)
                if row is not None and not row["legacy"]:
                    # self_ledger: same sizing as auto_place_order's spot sell
                    owned = max(0.0, row["owned"] - sold)
                    base_qty = min(owned if row["full"] else abs(usd) / row["unit_cost"],
                                   owned, held)
                    if base_qty <= 0:
                        return False
            try:
                res = order.place_spot_limit_order(
                    env, sym, "buy" if _buy else "sell", base_qty, price,
                    client_order_id=cid or _cid(), post_only=True)
            except Exception as e:
                if hasattr(e, "parkable"):  # lib/unconfirmed.OrderOutcomeUnknown
                    _spot_unknown(e, vid, sym, order, limit=True)
                raise
            if isinstance(res, dict) and res.get("order_id") is not None:
                sides[str(res["order_id"])] = "buy" if _buy else "sell"
            return res

        sides = {}  # order id → side, so a status read books a buy net of its fee

        def _spot_status(oid):
            row = order.get_spot_order(env, sym, oid)
            st = _norm_order(row)
            side = sides.get(str(oid))
            if (side == "buy" and row.get("commission") is None and not row.get("commissions")
                    and st["status"] in ("filled", "canceled") and st["executed_qty"] > 0
                    and hasattr(order, "get_spot_fill_fees")):
                # the order query has no fee (Binance): read the fills once, at the end
                if str(oid) not in fees:
                    try:
                        fees[str(oid)] = order.get_spot_fill_fees(env, sym, oid)
                    except Exception as e:
                        logging.warning(f"[venue_wiring] {symbol}: fill fees unreadable ({e})")
                        fees[str(oid)] = None
                if fees[str(oid)]:
                    row = {**row, "commissions": fees[str(oid)]}
            if side:
                st["book_qty"], known = spot_book_qty(vid, sym, side, row)
                if not known and str(oid) not in said:  # said once per order, not per poll
                    said.add(str(oid))
                    _book_spot_fill(vid, symbol, sym, side, row)
            return st

        said = set()
        fees = {}  # order id → {asset: fee} from the venue's fills

        def _spot_bbo():
            b = order.get_spot_bbo(env, sym)
            return float(b["bid"]), float(b["ask"])

        def _spot_unit_cost(_buy):
            row = None if _buy else _book_row(symbol, -1.0)
            return (row or {}).get("unit_cost")

        return {
            "venue": vid,
            "bbo": _spot_bbo,
            "unit_cost": _spot_unit_cost,
            "place": _place,
            "status": _spot_status,
            "cancel": lambda oid: order.cancel_spot_order(env, sym, oid),
            **({"cancel_cid": lambda c: _cancel_spot_cid(order, env, sym, c)}
               if _takes_kw(order.cancel_spot_order, "client_order_id") or hasattr(order, "find_spot_limit") else {}),
        }

    need = ("place_limit_order", "cancel_order", "get_order", "get_bbo")
    if not all(hasattr(order, n) for n in need):
        return None

    def _place(usd, price, cid, _buy, sold=0.0):
        qty = abs(usd) / price
        row = _book_row(symbol, usd if _buy else -usd) if reduce_only else None
        direction = "long" if not _buy else "short"  # closing that side
        if row is not None and not row["legacy"]:
            # self_ledger: `usd` is the book's USD (see auto_place_order)
            qty = _book_reduce_qty(env, vid, order, sym, direction, usd, row, sold,
                                   key=symbol)[0]
            if qty <= 0:
                return False
        elif reduce_only:
            qty = _reduce_qty(env, vid, order, sym, direction, qty)
        else:
            direction = "long" if _buy else "short"
            qty = _entry_qty(order, env, sym, qty)
        try:
            return order.place_limit_order(
                env, sym, direction, qty, price, client_order_id=cid or _cid(),
                reduce_only=reduce_only, post_only=True)
        except Exception as e:
            if hasattr(e, "parkable") and getattr(e, "venue", None):
                e.venue_symbol = sym  # the park is queried with the strategy's symbol (spec 4.1)
            raise

    def _swap_bbo():
        b = order.get_bbo(env, sym)
        return float(b["bid"]), float(b["ask"])

    def _unit_cost(_buy):
        # self_ledger reduce: the rate the chase counts its fills at — _book_row
        row = _book_row(symbol, 1.0 if _buy else -1.0) if reduce_only else None
        return (row or {}).get("unit_cost")

    def _room(_buy):
        # an entry's netted share, read once before its first fill (same rule
        # as auto_place_order: fills shrink the opposite side as they land)
        if reduce_only or not _own_only():
            return 0.0
        return _netted_room(env, vid, order, sym, "long" if _buy else "short")

    return {
        "venue": vid,
        "bbo": _swap_bbo,
        "unit_cost": _unit_cost,
        "netted_room": _room,
        "place": _place,
        "status": lambda oid: _norm_order(order.get_order(env, sym, oid)),
        "cancel": lambda oid: order.cancel_order(env, sym, order_id=oid),
        **({"cancel_cid": lambda c: order.cancel_order(env, sym, client_order_id=c)}
           if _takes_kw(order.cancel_order, "client_order_id") else {}),
    }


# a fee assumed when a spot BUY's fill reports none (BingX's order query has no
# fee field): above every official venue's taker rate, so the bot's book never
# holds a coin that did not arrive — at worst it owns a hair less than it bought
_SPOT_FEE_UNKNOWN_CAP = 0.002


def spot_book_qty(vid, sym, side, row):
    """(coins that actually moved for this spot fill — the bot's book quantity,
    unsigned; fee_known). `executed_qty` is the pre-fee fill and stays that for
    every other caller: on a BUY the venue takes its fee out of the coin bought
    (Binance / OKX / Gate report it as commission + commission_asset, Bybit's
    buy fee is always the base coin, measured), so the wallet holds executed −
    fee. Booking the pre-fee quantity would make every full close — close-all
    included — sell one fee's worth of the user's own coins of that asset. A fee
    paid in another asset (the quote, BNB) leaves the coin untouched. Sells: the
    official venues charge them in the quote (or BNB) — the coins that left are
    the fill. No fee field on a buy: _SPOT_FEE_UNKNOWN_CAP is assumed and the
    caller says so."""
    q = abs(float((row or {}).get("executed_qty") or 0))
    if side != "buy" or q <= 0:
        return q, True
    by_asset = row.get("commissions")
    if isinstance(by_asset, dict) and by_asset:
        # per-fill fee assets (Binance): only the part paid in the coin comes off it
        base_fee = sum(abs(float(v or 0)) for k, v in by_asset.items()
                       if str(k).upper() == _spot_base(sym))
        return float(f"{max(0.0, q - base_fee):.12g}"), True
    fee, asset = row.get("commission"), str(row.get("commission_asset") or "").upper()
    if fee is None or (not asset and vid != "bybit"):
        return float(f"{q * (1 - _SPOT_FEE_UNKNOWN_CAP):.12g}"), False
    fee = abs(float(fee))
    if (asset or _spot_base(sym)) == _spot_base(sym):
        return float(f"{max(0.0, q - fee):.12g}"), True
    return q, True


def _book_spot_fill(vid, symbol, sym, side, result):
    """A spot fill dict with `book_qty` (spot_book_qty) — what lib.portfolio
    and lib.execute book instead of executed_qty. An unknown buy fee is said
    once per fill (audit + log): the book is then a conservative estimate."""
    placed = dict(result)
    qty, known = spot_book_qty(vid, sym, side, placed)
    placed["book_qty"] = qty
    if not known:
        placed["fee_unknown"] = True
        logging.warning(f"[venue_wiring] {symbol}: {vid} reported no fee for this buy — booked "
                        f"{qty:g} of {placed.get('executed_qty')} (assumed "
                        f"{_SPOT_FEE_UNKNOWN_CAP:.1%} taken from the coin)")
        try:
            from lib import guard
            guard.audit('spot_fee_unknown', symbol=symbol, venue=vid,
                        executed_qty=placed.get("executed_qty"), booked=qty)
        except Exception:
            pass
    return placed


def _norm_order(row):
    row = dict(row or {})
    return {
        "status": _norm_status(row.get("status")),
        "orig_qty": float(row.get("orig_qty") or 0),
        "executed_qty": float(row.get("executed_qty") or 0),
        "avg_price": float(row.get("avg_price") or 0),
    }




def sweep_orphan_orders(on_each=None):
    """Cancel resting limit orders a dead reconciler left behind (chase posts
    them; a crash mid-chase strands one on the venue). Called once at
    reconciler startup — best-effort, never blocks the loop. Returns the count
    cancelled. on_each() runs before every venue call (the reconciler's
    progress stamp: one slow cancel at a time stays under the hang watch)."""
    tick = on_each if callable(on_each) else (lambda: None)
    env = read_env()
    vid = detect_venue(env)
    if vid is None:
        return 0
    order = importlib.import_module(f"lib.order_{venue_of(vid)}")
    lanes = []
    if hasattr(order, "get_open_orders") and hasattr(order, "cancel_order"):
        lanes.append((order.get_open_orders,
                      lambda s, oid: order.cancel_order(env, s, order_id=oid)))
    if hasattr(order, "get_spot_open_orders") and hasattr(order, "cancel_spot_order"):
        lanes.append((order.get_spot_open_orders,
                      lambda s, oid: order.cancel_spot_order(env, s, oid)))
    n = 0
    for fetch, cancel in lanes:
        tick()
        try:
            rows = fetch(env) or []
        except Exception as e:
            logging.warning(f"[venue_wiring] orphan sweep read failed: {e}")
            continue
        for row in rows:
            # ours only (guard.OWN_CID_RE): a user's own manual order never carries it
            if not guard.OWN_CID_RE.search(str(row.get("client_order_id") or "")):
                continue
            sym, oid = row.get("symbol"), row.get("order_id")
            if not sym or not oid:
                continue
            tick()
            try:
                cancel(sym, oid)
                n += 1
                logging.info(f"[venue_wiring] cancelled orphaned order {oid} on {sym}")
            except Exception as e:
                logging.warning(f"[venue_wiring] orphan cancel {oid} failed: {e}")
    return n


PROTECT_LEGS_PATH = p("state/protect_legs.json")
PROTECT_ALERT_EVERY_S = 6 * 3600
PROTECT_LOCK_TELL_S = 600   # a chase / limit close of ours locks contracts for a moment: not told
PROTECT_FULL_PASSES = 2     # passes in a row with every contract locked, and
PROTECT_FULL_TELL_S = 60    # how long, before it is told (P1): passes can be seconds apart


def _protect_words(vid, sym, side, reason, change):
    """The machine's own Telegram line (a runtime without the events channel): the api push copy, zh."""
    leg = f"{_label(vid)} 上 {sym} {'多單' if side == 'long' else '空單' if side == 'short' else ''}"
    if reason == "partial":
        return (f"{leg}部位大小變了。有一張停損停利單本來就只蓋部分部位，Blave 不改它的數量。"
                f"要它跟著新部位，請 agent 調整。")
    if reason == "rejected":
        head = f"🚨 {leg}的停損停利單觸發了，但交易所拒絕執行。部位還在，"
        if change == "replaced":
            return head + "Blave 已照目前可平的數量補掛。原因還不確定，補掛的單可能再被拒。要確認請 agent 查。"
        return (head + "可能已經沒有停損。"
                + ("價格已越過觸發價，Blave 現在不會補掛。" if change == "past"
                   else "Blave 還沒補掛，能掛時會自動補，價格越過觸發價就不掛。")
                + f"要平倉請直接到 {_label(vid)} 平，要留著請 agent 換價位重掛。")
    if reason == "rejected_gave_up":
        return (f"🚨 {leg}的停損停利單多次觸發，都被交易所拒絕。Blave 不再自動補掛，部位可能沒有停損。"
                f"要平倉請直接到 {_label(vid)} 平，要留著請 agent 查。")
    if reason == "restored":
        return f"{leg}的停損停利已補掛上。"
    if reason == "locked_full":
        return (f"🚨 {leg}整個部位都被掛著的平倉單鎖住。停損停利觸發時可能被交易所拒絕，要當成沒有停損。"
                f"平倉單撤掉後，停損停利就恢復。要馬上處理，請 agent 看那張平倉單。")
    if reason == "locked":
        return (f"⚠️ {leg}有一部分被掛著的平倉單鎖住。鎖住的部分，Blave 的停損停利蓋不到。"
                f"平倉單成交或撤掉後，Blave 會自動補齊。")
    if change not in ("up", "down"):
        return (f"⚠️ {leg}的停損停利單數量沒能對齊，觸發時可能被交易所拒絕。"
                f"Blave 每輪會自動重試，下單照常。要馬上處理，請 agent 查原因。")
    gap = ("多出來的部分沒有交易所停損。" if change == "up"
           else "停損單數量比部位多，觸發時可能被交易所拒絕。")
    return (f"⚠️ {leg}部位大小變了，停損停利單還是舊數量。{gap}"
            f"Blave 每輪會自動重試，下單照常。要馬上處理，請 agent 查原因。")


def _protect_alert(vid, sym, side, reason, change, err=None, replaced=None, past=None):
    """protect_not_resized: reason 'failed' (retried every round), 'partial' (a stop covering part
    of the leg, left as it is), 'locked' (contracts locked by a resting close: the stops cover the
    rest), 'restored' (a refused stop is back after the user was told none stands) — P2;
    'locked_full' (every contract locked: no stop can execute), 'rejected' (a stop triggered and
    the venue refused it; replaced = a new one stands, else past = the price is past its trigger), 'rejected_gave_up' (refused too often:
    no longer put back) — P1. change 'up' | 'down', None when the size did not change. The event, else (a runtime without
    the events channel) the machine's own Telegram. Never raises."""
    landed = None
    try:
        from lib.events import emit
        landed = emit("protect_not_resized", venue=vid, symbol=str(sym)[:40], side=side,
                      reason=reason, change=change, error=str(err)[:200] if err else None,
                      replaced=replaced, past=past)
    except Exception:
        pass
    if landed:
        return
    try:
        from lib.notify import send_text
        send_text(_protect_words(vid, sym, side, reason, "replaced" if replaced else "past" if past else change))
    except Exception as e:
        logging.warning(f"[venue_wiring] protect_not_resized notice dropped ({e})")


def _save_protect_legs(state):
    try:
        from lib.winreplace import atomic_replace
    except ImportError:  # half-updated workspace
        atomic_replace = os.replace
    os.makedirs(os.path.dirname(PROTECT_LEGS_PATH), exist_ok=True)
    tmp = f"{PROTECT_LEGS_PATH}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    atomic_replace(tmp, PROTECT_LEGS_PATH)


def _rejected_stops(vid, env, order, on_hold, tick):
    """Stops the venue refused at their trigger: told (P1), put back when that still protects, else
    tried again every pass until it is back or the position is gone. The user is told once that
    none stands, once instead that Blave stops trying (rejected_gave_up), and once that it is back (restored)."""
    find, put_back = getattr(order, "rejected_stops", None), getattr(order, "replace_rejected_stop", None)
    if find is None or put_back is None:
        return
    try:
        entries = find(env, on_each=tick)
    except Exception as e:
        logging.warning(f"[venue_wiring] {vid}: ended stops not checked ({e})")
        return
    for oid, rec in entries:
        try:
            sym, side, told = order.canonical_symbol(rec["symbol"]), rec["direction"], rec.get("told") or []
            if on_hold:   # refused too often: that, not the pause, is what stops it
                outcome, why = ("gave_up", None) if rec["tries"] >= order.REJECT_TRIES else ("pending", "paused")
            else:
                outcome, why = put_back(env, oid, rec, on_each=tick)
            if outcome == "wait":
                continue
            if outcome == "gave_up":
                logging.error(f"[venue_wiring] {vid} {sym} {side}: stop {oid} refused again ({rec.get('error')}), "
                              f"no longer put back")
                _protect_alert(vid, sym, side, "rejected_gave_up", None, rec.get("error"))
            if outcome == "pending":
                if "missing" not in told:
                    logging.error(f"[venue_wiring] {vid} {sym} {side}: stop {oid} was refused at its trigger "
                                  f"({rec.get('error')}), not put back: {why}")
                    _protect_alert(vid, sym, side, "rejected", None, rec.get("error"), replaced=False,
                                   past=why == "crossed")
                    order.settle_rejected(oid, told="missing")
                continue
            if outcome == "replaced":
                if "missing" in told:
                    _protect_alert(vid, sym, side, "restored", None)
                elif "replaced" not in told:
                    _protect_alert(vid, sym, side, "rejected", None, rec.get("error"), replaced=True)
            logging.info(f"[venue_wiring] {vid} {sym} {side}: refused stop {oid}: {outcome}")
            order.settle_rejected(oid)
        except Exception as e:
            logging.error(f"[venue_wiring] {vid}: refused stop {oid} not settled ({e})")


def resize_protection(on_each=None):
    """The reconciler, after each completed round: on a venue whose stops close a fixed
    quantity (venue_traits fixed_qty_stops), a leg whose size changed since the last pass
    gets its whole-leg stops re-placed by its order lib for the new size
    (resize_protective_orders). Whole-leg = at the size the stops were last aligned to
    ('aligned': what the re-placed ones got — available, so less than the position while a LIMIT
    close locks some — else the position when first seen). A leg with no stop is left alone; a
    stop covering part of the leg is left as it is and told once per order id. A leg seen for the
    first time, or one gone flat, is only recorded. The same re-placing runs with the size unchanged
    when the order lib's stop_alignment says a stop is over what the leg can close now (the venue
    takes it and refuses it at its trigger) or can have its count back; contracts locked for
    PROTECT_LOCK_TELL_S are told once per lock (all of them, PROTECT_FULL_PASSES in a row and PROTECT_FULL_TELL_S: P1). A stop refused at its trigger
    (_rejected_stops) is told at once (P1), held or not, and put back when that still protects. Nothing is placed while
    orders are held (HALT, the restart stop, an account hold): the old size stays recorded, so the
    change is taken up after 啟動下單. A failure keeps the old size too (retried next pass), told at most once per leg per
    PROTECT_ALERT_EVERY_S. Then the replaced-stop record is pruned (only here). Returns the legs
    re-placed; a position read that fails raises."""
    tick = on_each if callable(on_each) else (lambda: None)
    env = read_env()
    vid = detect_venue(env)
    if vid is None or not venue_traits.has(venue_of(vid), "fixed_qty_stops"):
        return []
    if venue_guessed(load_portfolio_config()):   # the round before it sent nothing either
        return []
    order = importlib.import_module(f"lib.order_{venue_of(vid)}")
    resize = getattr(order, "resize_protective_orders", None)
    if resize is None:
        logging.warning(f"[venue_wiring] {vid} declares fixed_qty_stops but lib.order_{vid} "
                        f"has no resize_protective_orders — stops not re-sized")
        return []
    on_hold = bool(guard.halted() or guard.restart_stopped() or guard.account_held(vid))
    _rejected_stops(vid, env, order, on_hold, tick)
    if on_hold:
        return []
    tick()
    acct = importlib.import_module(f"lib.account_{venue_of(vid)}")
    now = {f"{p['symbol']}|{p['side']}": float(p.get("size") or 0)
           for p in acct.get_positions(env) if float(p.get("size") or 0) > 0}
    try:
        state = load_json(PROTECT_LEGS_PATH)
    except FileNotFoundError:
        state = {}
    except (OSError, ValueError) as e:
        logging.warning(f"[venue_wiring] {PROTECT_LEGS_PATH} unreadable ({e}) — sizes recorded afresh")
        state = {}
    if not isinstance(state, dict) or state.get("venue") != vid:
        state = {}
    prev, alerted = state.get("legs") or {}, state.get("alerted") or {}
    was_aligned, told = state.get("aligned") or {}, state.get("partial_told") or {}
    since = state.get("locked_since") or {}
    legs, done = dict(now), []
    fit = {}
    if getattr(order, "stop_alignment", None):
        tick()
        try:
            fit = {f"{s}|{d}": v for (s, d), v in order.stop_alignment(env).items()}
        except Exception as e:
            logging.warning(f"[venue_wiring] {vid}: stops not checked against available ({e})")
            fit = None
    # since = when part of what a leg's stops cover got locked, full = passes in a row with all of it
    # locked, and since when. A leg one read did not list (an empty answer) keeps both, and what it was told
    full, gone = state.get("full_locked") or {}, state.get("gone") or {}
    gone = {k: int(gone.get(k) or 0) + 1 for k in {*since, *full, *gone, *(a.rsplit("|", 1)[0] for a in alerted)} - set(now)}
    kept = {k for k, n in gone.items() if n < 2}
    short = {k: v["short"] and v["available"] >= 1 for k, v in (fit or {}).items()}
    since = {k: float(since.get(k) or time.time()) for k in {*since, *short}
             if (k in now or k in kept) and short.get(k, k in since)}
    for k, v in (fit or {}).items():   # [passes, since when]
        n, t0 = full.get(k) or (0, time.time())
        full[k] = [n + 1, t0] if v["available"] < 1 else None
    full = {k: v for k, v in full.items() if v and (k in now or k in kept)}
    aligned = {k: was_aligned.get(k, prev[k] if k in prev else v) for k, v in now.items()}

    def tell(key, sym, side, reason, change, err=None):
        stamp = f"{key}|{reason}"
        if time.time() - float(alerted.get(stamp) or 0) >= PROTECT_ALERT_EVERY_S:
            alerted[stamp] = time.time()
            _protect_alert(vid, sym, side, reason, change, err)

    for key, size in sorted(now.items()):
        was = prev.get(key)
        changed = bool(was) and not math.isclose(was, size, rel_tol=1e-9, abs_tol=1e-12)
        leg = (fit or {}).get(key) or {}
        sym, side = key.rsplit("|", 1)
        for reason, on, due in (("locked", key in since, time.time() - since.get(key, time.time()) >= PROTECT_LOCK_TELL_S),
                                ("locked_full", key in full, key in full and full[key][0] >= PROTECT_FULL_PASSES
                                 and time.time() - full[key][1] >= PROTECT_FULL_TELL_S)):
            if not on:
                alerted.pop(f"{key}|{reason}", None)
            elif due and f"{key}|{reason}" not in alerted:
                alerted[f"{key}|{reason}"] = time.time()
                _protect_alert(vid, sym, side, reason, None)
        if leg.get("held") and leg["available"] < 1:
            if changed:
                legs[key] = was   # no stop can execute: taken up when the lock goes
            continue
        if not changed and not leg.get("off"):
            continue
        change = None if not changed else "up" if size > was else "down"
        tick()
        try:
            res = resize(env, sym, side, was_qty=aligned[key], on_each=tick)
        except Exception as e:
            legs[key] = was if was else size
            logging.error(f"[venue_wiring] {vid} {key}: stops not re-sized for {size} ({e})")
            tell(key, sym, side, "failed", change, e)
            continue
        alerted.pop(f"{key}|failed", None)
        aligned[key] = res["aligned"] if res and res.get("aligned") else size
        if res and res.get("replaced"):
            done.append(key)
            logging.info(f"[venue_wiring] {vid} {key}: stops re-placed for {size} ({res})")
        partial = [str(x) for x in (res or {}).get("partial") or []]
        moved = {a: b for a, b in (res or {}).get("replaced") or []}   # re-placed: told before stays told
        told[key] = [moved.get(x, x) for x in told.get(key) or []]
        if partial and changed:
            logging.info(f"[venue_wiring] {vid} {key}: stop(s) {partial} cover part of the leg — left")
            if set(partial) - set(told.get(key) or []):
                _protect_alert(vid, sym, side, "partial", change)
            told[key] = sorted({*partial, *(x for x in told[key] if x in moved.values())})
    prune = getattr(order, "prune_successors", None)
    if prune is not None:
        tick()
        try:
            prune(env)
        except Exception as e:
            logging.warning(f"[venue_wiring] {vid}: replaced-stop record not pruned ({e})")
    _save_protect_legs({"venue": vid, "legs": legs, "aligned": {k: v for k, v in aligned.items() if k in legs},
                        "locked_since": since, "full_locked": full, "gone": {k: gone[k] for k in kept},
                        "partial_told": {k: v for k, v in told.items() if k in legs and v},
                        "alerted": {k: v for k, v in alerted.items()
                                    if k.rsplit("|", 1)[0] in legs or k.rsplit("|", 1)[0] in kept}})
    return done


def _paper_contract_row(env, sym):
    """The paper account's position row for `sym` when it is held in
    contracts (unit "contracts", size in lots, contract_value), else None."""
    from lib import order_paper
    for p in order_paper.snapshot(env)["positions"]:
        if p["symbol"] == sym and p.get("unit") == "contracts":
            return p
    return None


def _paper_contract_order(env, symbol, signed_diff, asset_spec, reduce_only):
    """Paper leg of a futures_contracts / shares row: signed_diff is LOTS.
    Same shape as manager/reconciler._capital_place_order — round-half-up to
    a whole lot (math.floor(x + 0.5), not round(): banker's rounding sends a
    0.5 tie down to nothing), under half a lot places nothing, reduce_only
    caps at the held lots inside the paper lib. contract_value comes from the
    spec (TXF 200 / MXF 50 / TMF 10 — the platform writes it with the spec;
    shares carry 1); missing → refused loudly, never valued at a guess."""
    from lib import order_paper
    sym = split_key(symbol)[0]
    cv = (asset_spec or {}).get("contract_value")
    if (asset_spec or {}).get("type") == "shares" and cv is None:
        cv = 1
    try:
        cv = float(cv)
    except (TypeError, ValueError):
        cv = 0.0
    if not cv > 0:
        raise RuntimeError(f"{symbol}: asset_spec has no usable contract_value "
                           f"({(asset_spec or {}).get('contract_value')!r}) — a paper "
                           f"contract fill cannot be valued; fix portfolio_config asset_specs")
    lots = math.floor(abs(signed_diff) + 0.5)
    if lots < 1:
        return False
    direction = ("long" if signed_diff < 0 else "short") if reduce_only \
        else ("long" if signed_diff > 0 else "short")
    if reduce_only:
        # a position opened by the notional path before this spec existed
        # (size = USD ÷ mark, no unit): lots cannot net into it, so the
        # reduce closes the whole notional position instead — one order,
        # flat, and the next entry books lots. Never a PaperError every round.
        held = next((p for p in order_paper.snapshot(env)["positions"]
                     if p["symbol"] == sym and p.get("unit") != "contracts"), None)
        if held is not None:
            logging.warning(f"[venue_wiring] {sym}: paper holds a pre-spec notional "
                            f"position ({held['size']} base) — closing it whole")
            result = order_paper.place_market_order(
                env, sym, direction, float(held["size"]), client_order_id=_cid(),
                reduce_only=True)
            if result is False:
                return False
            placed = dict(result)
            placed["exchange"] = "paper"
            return placed
    margin = (asset_spec or {}).get("margin")
    if not reduce_only:
        try:
            margin = float(margin)
        except (TypeError, ValueError):
            margin = 0.0
        if not margin > 0:
            raise RuntimeError(f"{symbol}: asset_spec has no usable margin (initial margin "
                               f"per lot) — a paper contract entry cannot be leverage-checked; "
                               f"fix portfolio_config asset_specs")
    kw = {}
    try:
        if "currency" in inspect.signature(order_paper.place_contract_market_order).parameters:
            kw["currency"] = (asset_spec or {}).get("currency")
    except (TypeError, ValueError):
        pass  # half-updated workspace (an order_paper without FX): no currency, as before
    result = order_paper.place_contract_market_order(
        env, sym, direction, lots, cv, client_order_id=_cid(), reduce_only=reduce_only,
        margin=margin if not reduce_only else None, **kw)
    if result is False:
        return False
    placed = dict(result)
    placed["exchange"] = "paper"
    return placed


def query_parked_order(entry):
    """A parked order's outcome (lib/unconfirmed): (executed_qty, avg_price) once known,
    None while unknown — including any query failure. Read-only, with one exception:
    lib/order_hyperliquid's resolve_unknown_order signs a noop under the parked order's nonce
    (intent cancel, no position or money moves; it passes that lib's gates and hl_sign's checks)
    and trips the account's HALT itself when the key is refused, since this swallows errors.
    The venue lib's resolve_unknown_order when it has one (Binance: by order id or client id,
    with a userTrades cross-check), else get_order + its TERMINAL_STATUSES."""
    from lib.unconfirmed import outcome
    venue, sym, oid = entry.get("venue"), entry.get("venue_symbol"), entry.get("order_id")
    try:
        order = importlib.import_module(f"lib.order_{venue_of(venue)}")
        if entry.get("limit") and str(entry.get("key") or "").endswith("@spot"):
            return _spot_parked_outcome(order, venue, sym, entry)
        if hasattr(order, "resolve_unknown_order"):
            kw = {"limit": True} if entry.get("limit") and _takes_kw(order.resolve_unknown_order, "limit") else {}
            return order.resolve_unknown_order(read_env(), sym, order_id=oid,
                                               client_order_id=entry.get("client_order_id"),
                                               parked_at=entry.get("parked_at"), **kw)
        terminal = getattr(order, "TERMINAL_STATUSES", None)
        if not terminal or not hasattr(order, "get_order") or not oid:
            return None
        return outcome(order.get_order(read_env(), sym, oid), terminal)
    except Exception as e:
        logging.info(f"[venue_wiring] parked {venue} order {oid or entry.get('client_order_id')} "
                     f"not answered yet ({type(e).__name__}: {str(e)[:120]})")
        return None


def _parked_spot_row(order, env, sym, entry):
    """The spot order row of a parked order, by the venue's id, else by ours (it must be the row's
    own). None = not known; a venue that does not list it raises."""
    oid, cid = entry.get("order_id"), entry.get("client_order_id")
    if oid:
        return order.get_spot_order(env, sym, oid)
    if cid and _takes_kw(order.get_spot_order, "client_order_id"):
        row = order.get_spot_order(env, sym, client_order_id=cid)
    elif cid and hasattr(order, "find_spot_limit"):
        row = order.find_spot_limit(env, sym, cid) or {}
    else:
        return None
    return row if row.get("order_id") and row.get("client_order_id") == cid else None


def _spot_parked_outcome(order, venue, sym, entry):
    """query_parked_order for an order sent on the spot side (limit; a hand-written place_order may
    trade perps under a spot key, and parks without it): the venue lib's resolve_unknown_order asks
    its perp side, so the spot order row is read (_parked_spot_row; none = unknown). A buy's quantity
    is net of its fee, as every spot fill is booked (spot_book_qty)."""
    env = read_env()
    row = _parked_spot_row(order, env, sym, entry)
    if row is None:
        return None
    oid = entry.get("order_id") or row["order_id"]
    st = _norm_order(row)
    qty, price = st["executed_qty"], st["avg_price"]
    if qty <= 0:
        return (0.0, 0.0) if st["status"] == "canceled" else None
    if st["status"] not in ("filled", "canceled") or price <= 0:
        return None
    if entry.get("sign") == -1:
        return qty, price
    if row.get("commission") is None and hasattr(order, "get_spot_fill_fees"):
        try:
            row = {**row, "commissions": order.get_spot_fill_fees(env, sym, oid)}
        except Exception as e:
            logging.warning(f"[venue_wiring] {sym}: fill fees unreadable ({e})")
    return spot_book_qty(venue_of(venue), sym, "buy", row)[0], price


def cancel_parked_order(entry):
    """Cancel a parked limit order that may still rest (lib/unconfirmed limit=True), by its
    order id or our client id. True = the venue took the cancel (or said it is gone): its end
    is then read by query_parked_order — by the venue's id when the cancel found it (put on `entry`).
    False on any failure — retried next round."""
    venue, sym = entry.get("venue"), entry.get("venue_symbol")
    oid, cid = entry.get("order_id"), entry.get("client_order_id")
    spot = str(entry.get("key") or "").endswith("@spot")
    res = None
    try:
        order = importlib.import_module(f"lib.order_{venue_of(venue)}")
        if spot and oid:
            order.cancel_spot_order(read_env(), sym, oid)
        elif spot and cid and (_takes_kw(order.cancel_spot_order, "client_order_id")
                               or hasattr(order, "find_spot_limit")):
            res = _cancel_spot_cid(order, read_env(), sym, cid)
        elif spot:
            return False
        elif oid:
            order.cancel_order(read_env(), sym, order_id=oid)
        elif cid and _takes_kw(order.cancel_order, "client_order_id"):
            res = order.cancel_order(read_env(), sym, client_order_id=cid)
        else:
            return False
        if isinstance(res, dict) and res.get("found_order_id"):
            entry["order_id"] = str(res["found_order_id"])
        return True
    except Exception as e:
        logging.info(f"[venue_wiring] parked {venue} limit {oid or cid} not cancelled yet "
                     f"({type(e).__name__}: {str(e)[:120]})")
        return False


def auto_place_order(symbol, signed_diff, asset_spec=None, reduce_only=False,
                     exchange=None, sold=0.0, contributors=None):
    """Reconciler place_order: routes on the key's market. Spot buys are sized
    in QUOTE currency directly; spot sells in base qty capped at the wallet's
    inventory; swap converts USD at the live mark (get_mark_price contract).
    Below exchange minimum -> False (intentional skip).

    `exchange` is the target's routing from portfolio_config (passed through
    by reconcile when the wiring accepts it). Audit H3: if it names a
    DIFFERENT venue that is itself bound+official, this machine has two live
    venues and silently trading on the detected one is real money on the
    wrong exchange — loud-skip instead. A stale label (previous venue, keys
    gone) refuses an entry and lets a close through on the detected venue
    (route_gate), until the next amounts save re-routes it.

    self_ledger: a swap REDUCE leg is sized from the bot's own book, not the
    mark (_book_row / _book_reduce_qty); `sold` is the base an async execution
    already closed in earlier slices. The returned dict then also carries
    'unit_cost' (so a slicing caller counts progress in the book's USD, the
    unit signed_diff is in) and, when what is left of a full close can never
    be sold, 'writeoff': reason — with 'executed_qty': 0.0 and no order sent
    when there was nothing to send at all. Off, nothing here changes.

    contributors: the target row's strategies, for route_gate (their routes) and
    instrument_gate (whose bars)."""
    env = read_env()
    vid = detect_venue(env)
    if vid is None:
        _no_venue()
    route_gate(symbol, exchange, reduce_only, contributors)   # as it is on file: it tells a broken route by its type
    exchange = str(exchange or "").strip().lower()
    # Native-unit rows (lib.portfolio.NATIVE_UNIT_TYPES — spelled out here so
    # this file still imports beside an older lib/portfolio.py) carry lots or
    # shares in signed_diff; everything below sizes account currency at the
    # mark, so routing one there would send a wrong-sized real order. Paper
    # books them as lots (_paper_contract_order); no other auto-wired venue
    # has an order path for them (shares: none shipped anywhere yet).
    unit_type = (asset_spec or {}).get("type")
    if unit_type in ("futures_contracts", "shares"):
        if vid == "paper":
            return _paper_contract_order(env, symbol, signed_diff, asset_spec, reduce_only)
        raise RuntimeError(f"{symbol}: asset_spec.type {unit_type!r} is reconciled in "
                           f"native units — the {vid} auto-wire has no order path for it")
    if vid == "paper" and reduce_only and asset_spec is None:
        # a close-on-removal row has no spec (the strategy left the config);
        # the held paper position says what it is, and signed_diff is lots
        held = _paper_contract_row(env, split_key(symbol)[0])
        if held is not None:
            return _paper_contract_order(
                env, symbol, signed_diff,
                {"type": "futures_contracts", "contract_value": held["contract_value"]},
                reduce_only)
    if exchange and exchange != vid:
        if exchange in official_venues(env):
            msg = (f"target routed to {exchange} but this wiring is on {vid} — "
                   f"refusing to trade it on the wrong venue (re-save 下單設定 "
                   f"to re-route)")
            logging.error(f"[venue_wiring] {symbol}: {msg}")
            try:
                from lib.portfolio import _record_order_error
                _record_order_error(symbol, exchange, msg)
            except Exception:
                pass
            return False
    order = importlib.import_module(f"lib.order_{venue_of(vid)}")
    sym, market = split_key(symbol)
    cid = _cid()

    if market == "spot":
        if not hasattr(order, "place_spot_market_order"):
            raise RuntimeError(f"{vid} has no official spot layer — "
                               f"spot strategy cannot trade on it")
        base = _spot_base(sym)  # unknown quote raises — never trade blind (H1)
        if signed_diff > 0:
            result = _placing_spot(vid, sym, cid, order, env, "buy", quote_qty=abs(signed_diff))
            if result is not False:
                placed = _book_spot_fill(vid, symbol, sym, "buy", result)
                placed["exchange"] = vid
                return placed
        else:
            price = order.get_spot_price(env, sym)
            held = order.get_spot_balances(env).get(base, 0.0)
            qty = min(abs(signed_diff) / price, held)
            row = _book_row(symbol, signed_diff)
            if row is not None and row["legacy"]:
                return _spot_legacy_refused(symbol, vid)
            if row is not None and not row["legacy"]:
                # self_ledger: the bot's own coins at the book's rate, never
                # the wallet's (the wallet is the user's too) — see _book_row.
                # No lot rounding: the spot lib floors to its own precision.
                owned = max(0.0, row["owned"] - sold)
                want = owned if row["full"] else min(abs(signed_diff) / row["unit_cost"], owned)
                qty = min(want, held)
                # a wallet short of the book: believed on the second read only
                # (_account_short). Spot has no reduce-only order to let the
                # venue decide, so the first read sells what is there and waits.
                confirmed = owned > 0 and _account_short(symbol, held < owned * (1 - 1e-9))
                result = _placing_spot(vid, sym, cid, order, env, "sell", base_qty=qty) if qty > 0 else False
                if result is False:
                    if not (row["full"] and owned > 0) or (held <= 0 and not confirmed):
                        return False
                    return {"executed_qty": 0.0, "exchange": vid,
                            "writeoff": "account holds none of it" if held <= 0
                            else "below the venue minimum"}
                placed = dict(result)
                placed["exchange"] = vid
                placed["unit_cost"] = row["unit_cost"]
                why = _book_writeoff(row, qty, held, 0.0,
                                     float(placed.get("executed_qty") or 0), sold, confirmed)
                if why:
                    placed["writeoff"] = why
                return placed
            result = _placing_spot(vid, sym, cid, order, env, "sell", base_qty=qty)
    else:
        row = _book_row(symbol, signed_diff) if reduce_only else None
        # a close sized from the book needs no price (it sells the book's own
        # quantity) — without a mark it must still go out, not fail every round
        qty = 0.0 if row is not None and not row["legacy"] \
            else abs(signed_diff) / order.get_mark_price(env, sym)
        if row is not None:
            direction = "long" if signed_diff < 0 else "short"
            confirmed = short_read = False
            if row["legacy"]:
                held = lot = None
                if row["full"]:
                    seen = _held_base(env, vid, sym, direction)
                    if seen is not None and _account_short(symbol, seen == 0):
                        return {"executed_qty": 0.0, "exchange": vid,
                                "writeoff": "account holds none of it"}
                qty = _reduce_qty(env, vid, order, sym, direction, qty)
            else:
                netted = _netted_exit(env, vid, order, sym, direction, signed_diff, row, sold,
                                      key=symbol)
                if netted is not None:
                    return netted
                qty, held, lot, confirmed = _book_reduce_qty(
                    env, vid, order, sym, direction, signed_diff, row, sold, key=symbol)
                # an empty read not yet confirmed comes back as held=None
                short_read = held is None
                if qty <= 0:
                    why = _book_writeoff(row, qty, held, lot, 0.0, sold, confirmed)
                    return ({"executed_qty": 0.0, "exchange": vid, "writeoff": why}
                            if why else False)
        elif reduce_only:
            direction = "long" if signed_diff < 0 else "short"
            qty = _reduce_qty(env, vid, order, sym, direction, qty)
        else:
            instrument_gate(symbol, contributors=contributors)   # the strategies' bars decide (kline_venue)
            direction = "long" if signed_diff > 0 else "short"
            qty = _entry_qty(order, env, sym, qty)
            # how much of this entry will net into an opposite position already
            # on a one-way account — recorded in the book (netted_qty), the only
            # thing a later netted exit may undo (_netted_exit)
            netted_room = _netted_room(env, vid, order, sym, direction) if _own_only() else 0.0
        try:
            result = _placing(vid, sym, cid, order.place_market_order, env, sym, direction,
                              qty, client_order_id=cid, reduce_only=reduce_only)
        except Exception as e:
            if hasattr(e, "parkable") and not reduce_only:
                # lib/unconfirmed.OrderOutcomeUnknown: what of it nets into the user's opposite
                # position, for the book once it resolves (same as netted_qty on a fill)
                e.netted_room = netted_room if _own_only() else 0.0
            if not isinstance(e, ValueError):
                raise
            # the older bingx lib RAISES below-min (predates the False-skip
            # contract). WHITELIST the min-size wording (audit M2): the same
            # type also carries real faults (missing keys, underivable
            # symbol) that must surface, not become a silent "skip".
            if "below" in str(e) or "floors to" in str(e):
                result = False
            else:
                raise
        if row is not None and not row["legacy"]:
            if result is False:
                # the venue will not take it, and on a full close never will —
                # said only with the account in view: without a believed read
                # (failed, or empty and unconfirmed) "nothing to reduce" and
                # "too small" look the same from here
                return ({"executed_qty": 0.0, "exchange": vid,
                         "writeoff": "below the venue minimum"}
                        if row["full"] and held is not None else False)
            placed = dict(result)
            placed["exchange"] = vid
            placed["unit_cost"] = row["unit_cost"]
            executed = float(placed.get("executed_qty") or 0)
            if short_read and executed > 0:
                # the venue filled what the read said was not there
                _account_short(symbol, False)
            why = _book_writeoff(row, qty, held, lot, executed, sold, confirmed)
            if why:
                placed["writeoff"] = why
            return placed
    if result is False:
        return False
    placed = dict(result)
    placed["exchange"] = vid
    if market != "spot" and not reduce_only and netted_room:
        placed["netted_qty"] = float(f"{min(netted_room, float(placed.get('executed_qty') or 0)):.12g}")
    return placed
