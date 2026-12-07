"""CTPro send path (Windows desktop): a TW futures target goes to CTPro's signal folder instead of
the broker.

CTPro (磅礡資訊's order machine) reads one text file per product from a folder the user picks and
sends the broker whatever brings the account to the file's position. Blave still reads quotes,
positions and equity from the broker it is bound to; only the send leg moves here. Spec
`ctpro-desktop-2026-11-14.md` §3, §5.

The route lives in <base>/credentials/ctpro_route.json — written by the runtime only (desktop
setting), never by the agent (runtime/agent_turn denies its name and the folder). Absent = off,
and with the app's switch off it is never written: every check here is then a no-op and the
order libs behave as before.

  routed(venue)       True while the route is on for this venue. An existing file that cannot be
                      read counts as on: sending to the broker beside a CTPro that may be trading
                      the same account is the double order this path exists to prevent.
  refuse(...)         the three TW order libs' futures entry points call it first: routed → no
                      login, no broker call, RoutedToCTPro (audited).
  write_target(...)   the one writer of a target: the reconciler, manager/flatten.py and
                      manager/close_symbol.py. Every order-lib gate runs first (the restart stop,
                      the HALT freeze and the turn order lock, the account hold, an entry's
                      entry_blocked); a refusal writes nothing. Atomic replace in the folder,
                      retried for a file CTPro holds open, then read back.

A write is not a fill: CTPro sends it and the account read says when it is there.
"""
import json
import logging
import os
import re
import time

from lib import guard, venue_traits
try:
    from lib.winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py not landed, or without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_route.json")
STATE_PATH = os.path.join(_WS, "state", "ctpro_signal.json")

VENUES = (venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC)
ROOTS = ("TXF", "MXF", "TMF")
WRITERS = ("reconciler", "flatten", "close_symbol")
GRACE_S = 60
RETRY_FIRST_S = 0.05
RETRY_TOTAL_S = 2.0
_sleep = time.sleep


class RoutedToCTPro(Exception):
    """The venue sends through CTPro on this machine: the order lib sent nothing."""

    def __init__(self, venue, symbol):
        self.venue, self.symbol = venue, symbol
        super().__init__(
            f"{venue} futures orders go through CTPro on this machine — this {symbol} order was not "
            f"sent to the broker. Only Blave's reconciler, 關閉部位 and closing one symbol change "
            f"CTPro's target; never write the signal file yourself (references/manager.md › CTPro).")


class WriteFailed(Exception):
    """The signal file could not be replaced or read back. `since` = first failure of this root."""

    def __init__(self, msg, since):
        super().__init__(msg)
        self.since = since


def load_route():
    """The route dict, None when there is none. Raises ValueError / OSError when the file is there
    but unreadable."""
    try:
        route = load_json(ROUTE_PATH, encoding="utf-8")
    except FileNotFoundError:
        return None
    if not isinstance(route, dict):
        raise ValueError("ctpro route is not an object")
    return route


def routed(venue):
    try:
        route = load_route()
    except (OSError, ValueError) as e:
        logging.error(f"ctpro: route unreadable ({type(e).__name__}) — {venue} treated as routed")
        return venue in VENUES
    return bool(route) and route.get("on") is True and route.get("venue") == venue


def refuse(venue, symbol, **fields):
    if not routed(venue):
        return
    guard.audit("order_denied_ctpro", venue=venue, symbol=symbol, **fields)
    raise RoutedToCTPro(venue, symbol)


def signal_name(root):
    return f"Blave_{root}"


def line(root, target, max_lots):
    """§3.2: TXF1,Blave_TXF,0,0,<target>,0,0,<max lots>,0 — columns 3, 4, 6, 7, 9 stay 0."""
    return f"{root}1,{signal_name(root)},0,0,{int(target)},0,0,{int(max_lots)},0"


def _folder(route):
    folder = route.get("folder") if isinstance(route, dict) else None
    if not isinstance(folder, str) or not folder.strip():
        raise WriteFailed("ctpro: the route has no signal folder", time.time())
    return folder


def signal_path(root, folder):
    return os.path.join(folder, signal_name(root) + ".txt")


def _read_ascii(path):
    with open(path, encoding="ascii") as f:
        return f.read()


def read_signal(root, folder=None):
    """The file's content, None when it is not there."""
    folder = folder or _folder(load_route())
    try:
        return read_retry(_read_ascii, signal_path(root, folder))
    except FileNotFoundError:
        return None


def max_lots(venue, root):
    """Column 8: twice the lots every strategy routed to `venue` on `root` can hold, at least 1. It
    moves only when the portfolio does — never with the target (a close to 0 must not cap at 0).
    A strategy whose contract cannot be read counts toward every root."""
    from lib import portfolio
    cfg = portfolio.load_portfolio_config()
    exchanges = cfg.get("exchanges") or {}
    total = 0.0
    for name, amount in portfolio.strategy_amounts(cfg).items():
        if str(exchanges.get(name) or "").lower() != venue:
            continue
        try:
            key = portfolio._strategy_key(name)
        except Exception:
            key = None
        if key is None or portfolio.txf_root(key) == root:
            total += abs(float(amount))
    return max(1, int(round(total * 2)))


def legs(base, target):
    """[intent, …] of a move from `base` to `target` lots: away from 0 = entry, toward 0 = reduce,
    across 0 = both."""
    if target == base:
        return []
    if base and target and (base > 0) != (target > 0):
        return ["reduce", "entry"]
    return ["reduce"] if abs(target) < abs(base) else ["entry"]


def _gates(venue, root, base, target, source):
    for intent in legs(base, target):
        fields = {"venue": venue, "market": "futures", "symbol": root, "intent": intent,
                  "target": target, "base": base, "route": "ctpro", "source": source}
        guard.check_restart_stop(intent, fields)
        guard.check_account_hold(venue, intent, fields)
        if intent == "entry" and guard.entry_blocked():
            guard.audit("order_denied_halt", **fields)
            raise guard.Halted(f"state/HALT is set ({guard.halt_info()}) — {root} target {target} "
                               f"not written for CTPro. Only the user may clear the halt.")


def _load_state():
    try:
        state = load_json(STATE_PATH, encoding="utf-8")
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(state):
    try:
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        tmp = f"{STATE_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, STATE_PATH)
    except OSError as e:
        logging.warning(f"ctpro: {os.path.basename(STATE_PATH)} not written ({type(e).__name__})")


def _replace(tmp, dst):
    """os.replace, retried while CTPro holds the file open (WinError 5 / 32): RETRY_FIRST_S doubling,
    RETRY_TOTAL_S in all."""
    delay, waited = RETRY_FIRST_S, 0.0
    while True:
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if waited >= RETRY_TOTAL_S:
                raise
            _sleep(delay)
            waited += delay
            delay = min(delay * 2, RETRY_TOTAL_S - waited) or RETRY_FIRST_S


def _write(path, content):
    tmp = os.path.join(os.path.dirname(path), "~" + os.path.basename(path)[:-4] + ".tmp")
    try:
        with open(tmp, "w", encoding="ascii", newline="") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    if read_retry(_read_ascii, path) != content:
        raise OSError("read back differs from what was written")


def write_target(venue, root, target, *, base, source, lots_cap=None):
    """Set CTPro's target for `root` to `target` lots (signed). `base` = the position the move
    starts from (the book), for the gates' intents. Returns {'written': bool, 'content': str}:
    written False = the file already says it. Raises guard.Halted / guard.TurnMoneyBusy on a
    gate (nothing written), WriteFailed when the file did not land (audited; the root's first
    failure time is kept for the lag clock)."""
    if source not in WRITERS:
        raise ValueError(f"ctpro: write_target is for {', '.join(WRITERS)} only, not {source!r}")
    if venue not in VENUES or root not in ROOTS:
        raise ValueError(f"ctpro: {venue} {root} is not a TW index futures product CTPro takes here")
    if target != int(target) or base != int(base):
        raise ValueError(f"ctpro: lots are whole numbers ({base} → {target})")
    target, base = int(target), int(base)
    route = load_route()
    if not route or route.get("on") is not True or route.get("venue") != venue:
        raise RuntimeError(f"ctpro: {venue} is not routed to CTPro — nothing written")
    folder = _folder(route)
    _gates(venue, root, base, target, source)
    content = line(root, target, max_lots(venue, root) if lots_cap is None else lots_cap)
    path = signal_path(root, folder)
    try:
        if read_signal(root, folder) == content:
            return {"written": False, "content": content}
    except OSError:
        pass
    state = _load_state()
    row = state.get(root) if isinstance(state.get(root), dict) else {}
    try:
        _write(path, content)
    except OSError as e:
        since = row.get("failed_since") or time.time()
        state[root] = dict(row, failed_since=since, failed_target=target)
        _save_state(state)
        guard.audit("ctpro_write_failed", venue=venue, symbol=root, target=target, source=source,
                    error=type(e).__name__)
        code = getattr(e, "winerror", None) or getattr(e, "errno", None) or ""
        logging.error(f"ctpro: {signal_name(root)}.txt not written ({type(e).__name__} {code})")
        raise WriteFailed(f"CTPro signal file for {root} not written ({type(e).__name__})", since) from None
    state[root] = {"content": content, "target": target, "at": time.time(), "source": source}
    _save_state(state)
    guard.audit("ctpro_write", venue=venue, symbol=root, target=target, base=base, source=source)
    logging.info(f"ctpro: {signal_name(root)}.txt → {target} ({source})")
    return {"written": True, "content": content}


def account_net(rows, root):
    """Signed lots of `root` across every contract month in an account lib's get_positions()."""
    if isinstance(rows, dict):
        rows = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in rows.items()]
    capital = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}
    net = 0
    for r in rows or []:
        sym = str(r.get("symbol") or "").upper()
        m = re.match(r"^(MTX|TX|TM)\d{4}$", sym)
        if (capital[m.group(1)] if m else sym[:3] if sym[:3] in ROOTS else None) != root:
            continue
        size = int(round(float(r.get("size") or 0)))
        net += size if r.get("side") == "long" else -size if r.get("side") == "short" else 0
    return net


def wait_flat(read, roots, grace_s=None, poll_s=5.0, refresh=None):
    """Poll read() (an account lib's get_positions) until every root in `roots` reads 0 lots, at
    most grace_s (GRACE_S). Returns the roots still open ({root: lots}, or None for a read that failed)."""
    deadline = time.monotonic() + (GRACE_S if grace_s is None else grace_s)
    left = {r: None for r in roots}
    while True:
        if refresh:
            try:
                refresh()
            except Exception:
                pass
        try:
            rows = read()
            left = {r: account_net(rows, r) for r in roots}
            left = {r: n for r, n in left.items() if n}
        except Exception as e:
            logging.warning(f"ctpro: account read while waiting for the close failed ({type(e).__name__})")
        if not left or time.monotonic() >= deadline:
            return left
        _sleep(poll_s)
