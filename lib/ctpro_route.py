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

  check_tamper(venue) the reconciler's every round (and every write): a signal file that differs
                      from what this module last wrote was changed by something else — put back,
                      HALT (source reconciler). The agent's shell guard is a speed bump; this is
                      the check that does not depend on how the file was written.

A write is not a fill: CTPro sends it and the account read says when it is there.

B_READY: the book side (spec §13 B: parking every write, the widened claim, merged contract months,
the roll window) is not in this lib yet. Until it is, write_target refuses — a route turned on early
still keeps every order away from the broker (routed() and refuse() work), but no target reaches
CTPro. B's delivery sets it True with its tests.
"""
import contextlib
import json
import logging
import os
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

B_READY = False
_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_route.json")
# what this module last wrote per product — beside the route, out of the agent's reach (its name is in
# runtime/agent_turn's credentials guard): a record the agent could edit would let check_tamper "restore" it
STATE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_signal.json")
LOCK_DIR = os.path.join(_WS, "state")
LOCK_WAIT_S = 10
STALE_TMP_S = 300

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
    """The signal file could not be replaced or read back. `since` = this root's first failure,
    `first` = this is it (the caller's row is a new notice, not a repeat)."""

    def __init__(self, msg, since, first=True):
        super().__init__(msg)
        self.since, self.first = since, first


CHECK_WORDS = "：程式開著、交易開關是「交易進行中」、沒有勾「模」、這個商品建了群組而且倍數 1"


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
        logging.error(f"ctpro: route unreadable ({type(e).__name__}, pid {os.getpid()}) — {venue} treated as routed")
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


def file_target(content):
    """Column 5 of a well-formed signal line, None otherwise."""
    parts = (content or "").strip().split(",")
    try:
        return int(parts[4]) if len(parts) == 9 else None
    except ValueError:
        return None


def book_net(row):
    """Signed lots of a lib.portfolio.ledger_positions row (None / {} = 0)."""
    row = row or {}
    size = int(round(float(row.get("size") or 0)))
    return size if row.get("side") == "long" else -size if row.get("side") == "short" else 0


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
    """Raises OSError: a record that did not land is a write that did not happen."""
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = f"{STATE_PATH}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        _replace(tmp, STATE_PATH)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


class _LockBusy(OSError):
    pass


def _try_lock(fd):
    if os.name == "nt":
        import msvcrt
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def _root_lock(root):
    """One writer per product across processes (the reconciler, flatten, close_symbol)."""
    os.makedirs(LOCK_DIR, exist_ok=True)
    fd = os.open(os.path.join(LOCK_DIR, f"ctpro_{root}.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise _LockBusy(f"another Blave process is writing CTPro's {root} file")
            _sleep(0.1)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
    finally:
        os.close(fd)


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


def _sweep_temps(folder):
    """Temp files a killed writer left in the folder (older than STALE_TMP_S; a live writer's is seconds old)."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.startswith("~Blave_") and name.endswith(".tmp"):
            p = os.path.join(folder, name)
            try:
                if time.time() - os.path.getmtime(p) > STALE_TMP_S:
                    os.remove(p)
            except OSError:
                pass


def _write(path, content):
    """This process's own temp file in the folder, read back BEFORE it replaces the signal file;
    read again after, so a file something else put there in between is a failed write."""
    tmp = os.path.join(os.path.dirname(path), f"~{os.path.basename(path)[:-4]}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="ascii", newline="") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        if read_retry(_read_ascii, tmp) != content:
            raise OSError("temp file reads back different — not moved in")
        _replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    if read_retry(_read_ascii, path) != content:
        raise OSError("signal file reads back different from what was written")


def _restore_ok(venue, root, recorded, found):
    """Put Blave's last line back only when that is certain and safe: B_READY, the file still parses,
    the recorded target is no farther from 0 than what was found on the same side (or 0), and the gates
    pass for that move. Anything else only HALTs."""
    if not B_READY:
        return False
    rec, now = file_target(recorded), file_target(found)
    if rec is None or now is None or not (rec == 0 or ((rec > 0) == (now > 0) and abs(rec) <= abs(now))):
        return False
    try:
        _gates(venue, root, now, rec, "reconciler")
    except Exception:
        return False
    return True


def _restore(venue, root, folder, row, found):
    """The file is not what Blave wrote: put Blave's line back when _restore_ok, HALT either way, audit."""
    restored = False
    if isinstance(row.get("content"), str) and _restore_ok(venue, root, row["content"], found):
        try:
            _write(signal_path(root, folder), row["content"])
            restored = True
        except OSError:
            pass
    guard.audit("ctpro_tamper", venue=venue, symbol=root, restored=restored,
                found=None if found is None else found[:60])
    reason = (f"CTPro 訊號檔 {signal_name(root)} 被 Blave 以外的程式改過"
              f"{'，已改回' if restored else ''}並暫停。請先在 CTPro 關掉交易開關再檢查。")
    if not guard.halted():
        guard.trip_halt(reason, "reconciler", ctpro_tamper=root)
    return restored


def _recorded(row, folder):
    return (isinstance(row, dict) and row.get("folder") == folder
            and (isinstance(row.get("content"), str) or isinstance(row.get("pending"), str)))


def _tampered(row, current, folder):
    """The file differs from what Blave wrote (or is about to: `pending`, recorded before the write).
    No record for this folder: a file holding a position Blave never wrote is a tamper too."""
    if not _recorded(row, folder):
        return current is not None and file_target(current) != 0
    ok = [v for v in (row.get("content"), row.get("pending")) if isinstance(v, str)]
    if not isinstance(row.get("content"), str):
        ok.append(None)   # nothing landed here yet: a first write killed before its file is no tamper
    return current not in ok


def _quarantine(venue, folder, name):
    """A Blave_*.txt nobody here wrote: moved aside (kept, never deleted) and HALT."""
    src = os.path.join(folder, name)
    dst = f"{src}.quarantine-{int(time.time())}"
    try:
        os.replace(src, dst)
        moved = True
    except OSError:
        moved = False
    guard.audit("ctpro_tamper", venue=venue, file=name, quarantined=moved)
    if not guard.halted():
        guard.trip_halt(f"CTPro 訊號資料夾出現 Blave 沒寫過的檔（{name}），"
                        f"{'已移到旁邊' if moved else '移不走'}並暫停。請先在 CTPro 關掉交易開關再檢查。",
                        "reconciler", ctpro_tamper=name)


def check_tamper(venue):
    """Every product file that is not what this module wrote (changed, removed, or one it never wrote that
    holds a position) and every other Blave_*.txt in the folder: HALT (restored or set aside, never deleted).
    Returns what was hit."""
    try:
        route = load_route()
    except (OSError, ValueError):
        return []
    if not route or route.get("on") is not True or route.get("venue") != venue:
        return []
    folder = route.get("folder")
    if not isinstance(folder, str) or not folder.strip():
        return []
    _sweep_temps(folder)
    hit = []
    for root in ROOTS:
        with _root_lock(root):
            row = _load_state().get(root)
            try:
                current = read_signal(root, folder)
            except OSError:
                continue
            recorded = _recorded(row, folder)
            if not _tampered(row, current, folder):
                if recorded and current is not None and current == row.get("pending") != row.get("content"):
                    # the write landed and its writer died before the record did: the record catches up
                    state = _load_state()
                    state[root] = dict(row, content=current, pending=None)
                    try:
                        _save_state(state)
                    except OSError:
                        pass
                continue
            if recorded:
                _restore(venue, root, folder, row, current)
            else:
                _quarantine(venue, folder, signal_name(root) + ".txt")
            hit.append(root)
    known = {signal_name(r).lower() + ".txt" for r in ROOTS}
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    for name in names:
        if name.lower().startswith("blave_") and name.lower().endswith(".txt") and name.lower() not in known:
            _quarantine(venue, folder, name)
            hit.append(name)
    return hit


def write_target(venue, root, target, *, base, source, lots_cap=None):
    """Set CTPro's target for `root` to `target` lots (signed). `base` = the book, the move's start
    when the file says nothing; the gates' intents run from the file's current target (what CTPro
    moves from). Returns {'written': bool, 'content': str}: written False = the file already says
    it. Raises guard.Halted / guard.TurnMoneyBusy on a gate or a tampered file (nothing written,
    the tamper put back and HALT), WriteFailed when the file did not land (audited; the root's
    first failure time is kept for the lag clock)."""
    if not B_READY:
        raise RuntimeError("ctpro: writing CTPro targets is off until the book side ships (B_READY) — "
                           "nothing written")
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
    try:
        with _root_lock(root):
            return _write_locked(venue, root, target, base, source, lots_cap, folder)
    except (_LockBusy, _Unsaved) as e:
        _failed(venue, root, target, source, e)


class _Unsaved(OSError):
    pass


def _failed(venue, root, target, source, err):
    """A write that did not happen (or happened without its record): the root's lag clock, audited,
    WriteFailed. `first` = this root had no failure open (the caller's row is a new notice)."""
    try:
        state = _load_state()
        row = state.get(root) if isinstance(state.get(root), dict) else {}
    except Exception:
        state, row = {}, {}
    first = not row.get("failed_since")
    since = row.get("failed_since") or time.time()
    state[root] = dict(row, failed_since=since, failed_target=target)
    try:
        _save_state(state)
    except OSError:
        pass
    guard.audit("ctpro_write_failed", venue=venue, symbol=root, target=target, source=source,
                error=type(err).__name__)
    code = getattr(err, "winerror", None) or getattr(err, "errno", None) or ""
    logging.error(f"ctpro: {signal_name(root)}.txt not written ({type(err).__name__} {code})")
    raise WriteFailed(f"CTPro signal file for {root} not written ({type(err).__name__})", since, first) from None


def _write_locked(venue, root, target, base, source, lots_cap, folder):
    state = _load_state()
    row = state.get(root) if isinstance(state.get(root), dict) else {}
    try:
        current = read_signal(root, folder)
    except OSError:
        current = None
    if _tampered(row, current, folder):
        if _recorded(row, folder):
            _restore(venue, root, folder, row, current)
        else:
            _quarantine(venue, folder, signal_name(root) + ".txt")
        raise guard.Halted(f"CTPro's {root} signal file was changed outside Blave — trading paused; "
                           f"{target} not written")
    now = file_target(current)
    _gates(venue, root, base if now is None else now, target, source)
    content = line(root, target, max_lots(venue, root) if lots_cap is None else lots_cap)
    mine = {k: row.get(k) for k in ("content",)} if row.get("folder") == folder else {"content": None}
    if current == content:
        if row.get("failed_since"):
            state[root] = {k: v for k, v in row.items() if not k.startswith("failed_")}
            try:
                _save_state(state)
            except OSError:
                pass
        return {"written": False, "content": content}
    # recoverable order: the target about to be written is on record first, so a writer killed after the
    # file landed leaves a file check_tamper knows (pending), never one it would "restore" over
    state[root] = dict(row, **mine, pending=content, folder=folder)
    try:
        _save_state(state)
    except OSError as e:
        raise _Unsaved(f"record not saved before the write ({type(e).__name__})") from None
    try:
        _write(signal_path(root, folder), content)
    except OSError as e:
        state[root] = dict(row, **mine, pending=None, folder=folder)
        try:
            _save_state(state)
        except OSError:
            pass
        _failed(venue, root, target, source, e)
    state[root] = {"content": content, "pending": None, "target": target, "at": time.time(),
                   "source": source, "folder": folder}
    try:
        _save_state(state)
    except OSError as e:
        # the file says the new target, the record still has it as pending: not a tamper, but not done
        raise _Unsaved(f"record not saved after the write ({type(e).__name__})") from None
    guard.audit("ctpro_write", venue=venue, symbol=root, target=target, base=base, source=source)
    logging.info(f"ctpro: {signal_name(root)}.txt → {target} ({source})")
    return {"written": True, "content": content}


def account_net(rows, root):
    """Signed lots of `root` across every contract month in an account lib's get_positions()."""
    from lib.account_capital import _FUT_RE
    if isinstance(rows, dict):
        rows = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in rows.items()]
    capital = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}
    net = 0
    for r in rows or []:
        sym = str(r.get("symbol") or "").strip().upper()
        m = _FUT_RE.match(sym)
        if (capital[m.group(1)] if m else sym[:3] if sym[:3] in ROOTS else None) != root:
            continue
        size = int(round(float(r.get("size") or 0)))
        net += size if r.get("side") == "long" else -size if r.get("side") == "short" else 0
    return net


def market_shut():
    """TAIFEX regular session closed (lib/tw_clock), or a session hour on a day Blave's trading calendar
    says is closed (lib.data._tw_feed_closed, the holiday table; one short try, unknown = open): CTPro's
    order would only queue to the open."""
    try:
        from lib import tw_clock
        if tw_clock.queued_until() is not None:
            return True
    except Exception:
        return False
    try:
        from lib import data
        from lib.venue_wiring import read_env
        env = read_env(os.path.join(_WS, ".env"))
        return data._tw_feed_closed(time.time(), {"api-key": env.get("blave_api_key", ""),
                                                  "secret-key": env.get("blave_secret_key", "")}) is True
    except Exception:
        return False


def wait_flat(read, roots, grace_s=None, poll_s=5.0, refresh=None):
    """Poll read() (an account lib's get_positions) until every root in `roots` reads 0 lots, at
    most grace_s (GRACE_S; one read only while the market is shut — nothing fills then). Returns
    the roots still open ({root: lots}, or None for a read that failed)."""
    grace = 0 if market_shut() else (GRACE_S if grace_s is None else grace_s)
    deadline = time.monotonic() + grace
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


def close_row(root, still, source):
    """(message, extra) for a product written 0 and not flat yet: after hours it waits for the open;
    in session it is CTPro not following. Both rows give the two ways out."""
    held = "帳上讀不到" if still is None else f"帳上還有 {still:+d} 口"
    if market_shut():
        msg = (f"{source}: 已請 CTPro 把 {root} 平掉，{held}。現在收盤，CTPro 開盤後才會送；"
               f"開盤後按「重新檢查」。要現在處理，先在 CTPro 關掉交易開關，再按「改由 Blave 直接平」。")
        reason = "ctpro_queued"
    else:
        msg = (f"{source}: 已請 CTPro 把 {root} 平掉，{held}。請到 CTPro 確認{CHECK_WORDS}。"
               f"處理後按「重新檢查」，或先在 CTPro 關掉交易開關，再按「改由 Blave 直接平」。")
        reason = "ctpro_lag"
    return msg, {"kind": "manual_close_required", "symbols": root, "reason": reason,
                 "exits": ["recheck", "direct"]}
