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

B_READY = False
_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_route.json")
# what this module last wrote per product — beside the route, out of the agent's reach (its name is in
# runtime/agent_turn's credentials guard): a record the agent could edit would let check_tamper "restore" it
STATE_PATH = os.path.join(os.path.dirname(_WS), "credentials", "ctpro_signal.json")
# the locks and the busy counts sit beside the record, out of the agent's reach: a lock held by something
# else must not keep the tamper check skipping (a held lock counts toward the same limit as a held file)
LOCK_DIR = os.path.join(os.path.dirname(_WS), "credentials")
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
    # lib/sinopac_worker._ctpro_routed is this function's twin for 永豐 (it does not import this module): change both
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


_LINE_RE = re.compile(r"(TXF|MXF|TMF)1,Blave_\1,0,0,(-?\d+),0,0,\d+,0")


def file_target(content):
    """Column 5 of exactly the line this module writes (no BOM, no other byte), None otherwise."""
    m = _LINE_RE.fullmatch(content or "")
    return int(m.group(2)) if m else None


def book_net(row):
    """Signed lots of a lib.portfolio.ledger_positions row (None / {} = 0)."""
    row = row or {}
    size = int(round(float(row.get("size") or 0)))
    return size if row.get("side") == "long" else -size if row.get("side") == "short" else 0


def read_signal(root, folder=None):
    """The file's content (bytes that are not ASCII read as U+FFFD), None when it is not there; OSError
    (_ReadBusy) when it is there but cannot be read now."""
    return _current(root, folder or _folder(load_route()))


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
                               f"not written for CTPro. Trading is paused. Only the user resumes trading "
                               f"(啟動下單 on the 自動下單 page); never clear the halt for them.")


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
        if read_retry(_read_bytes, tmp) != content.encode("ascii"):
            raise OSError("temp file reads back different — not moved in")
        _replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    if read_retry(_read_bytes, path) != content.encode("ascii"):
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


STUCK_WORDS = "確認 CTPro 這個商品的部位後，按「關閉部位」把它寫成 0，Blave 就會重新對齊。"


def _restore(venue, root, folder, row, found):
    """The file is not what Blave wrote: put Blave's line back when _restore_ok, audit; returns the item
    _trip_tamper HALTs on. Not put back (removed, the other side, unreadable): the way out is writing 0
    (關閉部位 / closing the symbol), which write_target lets through for a tampered file."""
    restored = False
    if isinstance(row.get("content"), str) and _restore_ok(venue, root, row["content"], found):
        try:
            _write(signal_path(root, folder), row["content"])
            restored = True
        except OSError:
            pass
    guard.audit("ctpro_tamper", venue=venue, symbol=root, restored=restored,
                found=None if found is None else str(found)[:60])
    # UNREADABLE: a folder (or anything else) in the file's place — writing 0 cannot land until it is gone
    kind = "occupied" if found == UNREADABLE else "restored" if restored else "stuck"
    return {"kind": kind, "name": signal_name(root), "tag": root}


def _norm_folder(folder):
    """One spelling per folder (trailing slash, ./.., case on Windows), for the record's folder field."""
    if not isinstance(folder, str) or not folder.strip():
        return None
    return _normcase(os.path.normpath(os.path.realpath(folder)))


_normcase = os.path.normcase


def _recorded(row, folder):
    return (isinstance(row, dict) and _norm_folder(row.get("folder")) == _norm_folder(folder)
            and (isinstance(row.get("content"), str) or isinstance(row.get("pending"), str)))


def _tampered(row, current, folder):
    """The file differs from what Blave wrote (or is about to: `pending`, recorded before the write).
    No record for this folder: a file holding a position Blave never wrote (or one that is not a
    Blave line at all) is a tamper too."""
    if not _recorded(row, folder):
        return current is not None and file_target(current) != 0
    ok = [v for v in (row.get("content"), row.get("pending")) if isinstance(v, str)]
    if not isinstance(row.get("content"), str):
        ok.append(None)   # nothing landed here yet: a first write killed before its file is no tamper
    return current not in ok


def _quarantine(venue, folder, name, move=True):
    """A Blave_*.txt nobody here wrote: moved aside (kept, never deleted; move=False: left); returns the
    item _trip_tamper HALTs on."""
    src = os.path.join(folder, name)
    dst = f"{src}.quarantine-{int(time.time())}"
    moved = False
    if move:
        try:
            os.replace(src, dst)
            moved = True
        except OSError:
            moved = False
    guard.audit("ctpro_tamper", venue=venue, file=name, quarantined=moved)
    return {"kind": "quarantine", "name": name, "tag": name, "state": "moved" if moved else "stuck" if move else "left"}


# one HALT per check: the sentence of the first kind present, naming every item of that kind
_KIND_ORDER = ("occupied", "stuck", "unchecked", "quarantine", "restored")
_QUARANTINE_WORDS = {"stuck": "移不走", "left": "還在原處", "moved": "已移到旁邊"}


def _tamper_reason(items):
    kind = next(k for k in _KIND_ORDER if any(i["kind"] == k for i in items))
    pick = [i for i in items if i["kind"] == kind]
    if kind == "quarantine":
        state = next(st for st in _QUARANTINE_WORDS if any(i["state"] == st for i in pick))
        pick = [i for i in pick if i["state"] == state]
    names = "、".join(i["name"] for i in pick)
    if kind == "occupied":
        txt = "、".join(f"{i['name']}.txt" for i in pick)
        reason = (f"CTPro 訊號檔 {txt} 的位置被一個資料夾或別的東西佔住並暫停。請先在 CTPro "
                  f"關掉交易開關，到 CTPro 訊號資料夾刪掉 {txt} 這個資料夾，再按「關閉部位」。")
    elif kind == "stuck":
        reason = f"CTPro 訊號檔 {names} 被 Blave 以外的程式改過並暫停。請先在 CTPro 關掉交易開關，" + STUCK_WORDS
    elif kind == "unchecked":
        reason = f"CTPro 訊號檔 {names} 檢查不了並暫停。請先在 CTPro 關掉交易開關，" + STUCK_WORDS
    elif kind == "quarantine":
        reason = (f"CTPro 訊號資料夾出現 Blave 沒寫過的檔（{names}），{_QUARANTINE_WORDS[pick[0]['state']]}"
                  f"並暫停。請先在 CTPro 關掉交易開關再檢查。")
    else:
        reason = f"CTPro 訊號檔 {names} 被 Blave 以外的程式改過，已改回並暫停。請先在 CTPro 關掉交易開關再檢查。"
    return reason, pick


def _trip_tamper(items):
    """HALT once for everything one check found, after every put-back it could do (a HALT tripped
    earlier would refuse the later ones). Already halted: kept as is, except a reason this module wrote
    saying a stray file is still there, which is reworded once that file has been moved aside."""
    if not items:
        return
    if not guard.halted():
        reason, pick = _tamper_reason(items)
        extra = {"ctpro_tamper": pick[0]["tag"]}
        if pick[0].get("state") == "left":
            extra["ctpro_left"] = [i["name"] for i in pick]
        guard.trip_halt(reason, "reconciler", **extra)
        return
    moved = {i["name"]: i for i in items if i.get("state") == "moved"}

    def all_left_moved(info):
        left = info.get("ctpro_left")
        return isinstance(left, list) and bool(left) and set(left) <= set(moved)

    info = guard.halt_info() or {}
    if all_left_moved(info):
        guard.reword_halt(_tamper_reason([moved[n] for n in info["ctpro_left"]])[0], only_if=all_left_moved,
                          ctpro_left=None)


class _ReadBusy(OSError):
    """The signal file exists but cannot be read now (CTPro / Defender hold it): not a tamper."""


UNREADABLE = "\ufffd"   # what _current gives for a path that is there but is no file Blave can read


def _current(root, folder):
    """The file's text, None when it is not there. Bytes that are not a Blave line (a BOM, any non-ASCII)
    come back as text that matches no record and parses as no target — a tamper, never an error that
    stops the check; so does a path that is there and is not a readable file (a folder in its place).
    Only a file held open (PermissionError on a regular file: CTPro or Defender) is _ReadBusy."""
    path = signal_path(root, folder)
    try:
        raw = read_retry(_read_bytes, path)
    except FileNotFoundError:
        return None
    except PermissionError as e:
        if os.path.isfile(path):
            raise _ReadBusy(f"{signal_name(root)}.txt held open ({type(e).__name__})") from None
        return UNREADABLE
    except OSError:
        return UNREADABLE
    return raw.decode("ascii", errors="replace")


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _promote(root, folder, row, current):
    """After the round confirmed the file: a pending the file now shows becomes the content (its writer
    died before the record); a pending the file does not show is dropped (that write never landed)."""
    if not _recorded(row, folder) or row.get("pending") is None:
        return
    pending = row["pending"]
    if current == pending:
        _patch(root, content=current, pending=None)
    elif current == row.get("content"):
        _patch(root, pending=None)


def _unchecked(venue, root, err):
    logging.error(f"ctpro: {signal_name(root)} check failed ({type(err).__name__}) — HALT")
    guard.audit("ctpro_tamper", venue=venue, symbol=root, error=type(err).__name__)
    return {"kind": "unchecked", "name": signal_name(root), "tag": root}


def check_tamper(venue, act=True):
    """Every product file that is not what this module wrote (changed, removed, not a Blave line, or one
    it never wrote that holds a position) and every other Blave_*.txt in the folder: HALT (restored or
    set aside, never deleted). One product's error never stops the others. Returns what was hit.
    act=False (the reconciler's every poll, also while a hold or the restart stop keeps rounds from
    running): no temp sweep, no re-record, and the busy limit counts time, not polls. A line is still put
    back when _restore_ok (its gates refuse it during the restart stop or after a HALT) and a stray file
    is still set aside, except during the restart stop — the poll runs first, so a safe put-back skipped
    here would never happen."""
    try:
        route = load_route()
    except (OSError, ValueError):
        return []
    if not route or route.get("on") is not True or route.get("venue") != venue:
        return []
    folder = route.get("folder")
    if not isinstance(folder, str) or not folder.strip():
        return []
    if act:
        _sweep_temps(folder)
    move = act or not guard.restart_stopped()
    hit, items = [], []
    for root in ROOTS:
        try:
            with _root_lock(root):
                row = _load_state().get(root)
                try:
                    current = _current(root, folder)
                except _ReadBusy:
                    if _busy_too_long(root, count_round=act):
                        raise   # → the except below: HALT as a check that cannot finish
                    continue   # held open right now: next round reads it
                _busy_clear(root)
                if not _tampered(row, current, folder):
                    if act:
                        _promote(root, folder, row, current)
                    continue
                if _recorded(row, folder):
                    items.append(_restore(venue, root, folder, row, current))
                else:
                    items.append(_quarantine(venue, folder, signal_name(root) + ".txt", move=move))
                hit.append(root)
        except _LockBusy as e:
            if not _busy_too_long(root, count_round=act):
                continue   # another Blave writer has it for a moment: next round checks
            items.append(_unchecked(venue, root, e))
            hit.append(root)
        except Exception as e:  # noqa: BLE001 — a check that cannot finish is treated as the tamper it may be
            items.append(_unchecked(venue, root, e))
            hit.append(root)
    known = {signal_name(r).lower() + ".txt" for r in ROOTS}
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    for name in names:
        if name.lower().startswith("blave_") and name.lower().endswith(".txt") and name.lower() not in known:
            items.append(_quarantine(venue, folder, name, move=move))
            hit.append(name)
    _trip_tamper(items)
    return hit


BUSY_MAX_ROUNDS = 3
BUSY_MAX_S = 60
BUSY_EXPIRE_S = 600


def _busy_path(root):
    return os.path.join(LOCK_DIR, f"ctpro_busy_{root}.json")


def _save_busy(root, doc):
    """One small file per product, written without any lock (a held lock must not stop the count)."""
    os.makedirs(LOCK_DIR, exist_ok=True)
    tmp = f"{_busy_path(root)}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        _replace(tmp, _busy_path(root))
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _busy_too_long(root, count_round=True):
    """One more check this product could not finish (its file held open, or its lock held). True from
    the BUSY_MAX_ROUNDS-th reconcile round in a row (count_round: the 5-second polls count time only), once
    BUSY_MAX_S have passed since the first, or when the count cannot be saved. A count last seen over
    BUSY_EXPIRE_S ago (the machine was off) starts over."""
    now = time.time()
    try:
        doc = load_json(_busy_path(root), encoding="utf-8")
        doc = doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        doc = {}
    if now - float(doc.get("last") or 0) > BUSY_EXPIRE_S:
        doc = {}
    since = float(doc.get("since") or now)
    rounds = int(doc.get("rounds") or 0) + (1 if count_round else 0)
    try:
        _save_busy(root, {"since": since, "last": now, "rounds": rounds})
    except OSError:
        return True
    return rounds >= BUSY_MAX_ROUNDS or now - since >= BUSY_MAX_S


def _busy_clear(root):
    try:
        os.remove(_busy_path(root))
    except FileNotFoundError:
        pass
    except OSError:
        pass   # held for a moment: it expires on its own (BUSY_EXPIRE_S)


@contextlib.contextmanager
def _state_lock():
    """The record is one file for every product: each read-modify-write holds this (inside a product's
    lock when both are held — always that order)."""
    os.makedirs(LOCK_DIR, exist_ok=True)
    fd = os.open(os.path.join(LOCK_DIR, "ctpro_signal.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise _LockBusy("another Blave process holds CTPro's record")
            _sleep(0.05)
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


def _put(root, row):
    """Replace one product's record row, the others re-read under the lock. Raises OSError."""
    with _state_lock():
        state = _load_state()
        state[root] = row
        _save_state(state)


def _patch(root, **fields):
    """Update fields of one product's row (a None value drops the field). Raises OSError."""
    with _state_lock():
        state = _load_state()
        row = dict(state.get(root) if isinstance(state.get(root), dict) else {})
        for k, v in fields.items():
            if v is None:
                row.pop(k, None)
            else:
                row[k] = v
        state[root] = row
        _save_state(state)


def write_target(venue, root, target, *, base, source, lots_cap=None):
    """Set CTPro's target for `root` to `target` lots (signed). `base` = the book, the move's start
    when the file says nothing; the gates' intents run from the file's current target (what CTPro
    moves from). Returns {'written': bool, 'content': str}: written False = the file already says
    it. Raises guard.Halted / guard.TurnMoneyBusy on a gate or a tampered file (HALT; nothing written
    but a 0 from the user's close — the way out of a tamper that could not be put back), WriteFailed
    when the file did not land or cannot be read now (audited; the root's first failure time is kept
    for the lag clock)."""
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
    except (_LockBusy, _Unsaved, _ReadBusy) as e:
        _failed(venue, root, target, source, e)


class _Unsaved(OSError):
    pass


USER_CLOSES = ("flatten", "close_symbol")


def _failed(venue, root, target, source, err):
    """A write that did not happen (or happened without its record): the root's lag clock, audited,
    WriteFailed. `first` = this root had no failure open (the caller's row is a new notice)."""
    first, since = True, time.time()
    try:
        with _state_lock():
            state = _load_state()
            row = dict(state.get(root) if isinstance(state.get(root), dict) else {})
            first = not row.get("failed_since")
            since = row.get("failed_since") or since
            row.update(failed_since=since, failed_target=target)
            state[root] = row
            _save_state(state)
    except OSError:
        pass
    guard.audit("ctpro_write_failed", venue=venue, symbol=root, target=target, source=source,
                error=type(err).__name__)
    code = getattr(err, "winerror", None) or getattr(err, "errno", None) or ""
    logging.error(f"ctpro: {signal_name(root)}.txt not written ({type(err).__name__} {code})")
    raise WriteFailed(f"CTPro signal file for {root} not written ({type(err).__name__})", since, first) from None


def _write_locked(venue, root, target, base, source, lots_cap, folder):
    row = _load_state().get(root)
    row = row if isinstance(row, dict) else {}
    current = _current(root, folder)
    tampered = _tampered(row, current, folder)
    if tampered:
        _trip_tamper([_restore(venue, root, folder, row, current) if _recorded(row, folder)
                      else _quarantine(venue, folder, signal_name(root) + ".txt")])
        if not (target == 0 and source in USER_CLOSES):
            raise guard.Halted(f"CTPro's {root} signal file was changed outside Blave — trading paused; "
                               f"{target} not written")
        current = _current(root, folder)
    now = file_target(current)
    if tampered:
        # the user's close of a product whose file is not Blave's: 0 is always toward flat; it passes the
        # gates a reduce passes (HALT lets it through only under the user's close pass)
        _gates(venue, root, now or 1, target, source)
    else:
        _gates(venue, root, base if now is None else now, target, source)
    content = line(root, target, max_lots(venue, root) if lots_cap is None else lots_cap)
    mine = row.get("content") if _recorded(row, folder) else None
    if current == content and not tampered:
        if row.get("failed_since"):
            try:
                _patch(root, failed_since=None, failed_target=None)
            except OSError:
                pass
        return {"written": False, "content": content}
    # recoverable order: the target about to be written is on record first, so a writer killed after the
    # file landed leaves a file check_tamper knows (pending), never one it would "restore" over
    nfolder = _norm_folder(folder)
    try:
        _patch(root, content=mine, pending=content, folder=nfolder)   # an open failure clock stays
    except OSError as e:
        raise _Unsaved(f"record not saved before the write ({type(e).__name__})") from None
    try:
        _write(signal_path(root, folder), content)
    except OSError as e:
        try:
            _patch(root, pending=None)
        except OSError:
            pass
        _failed(venue, root, target, source, e)
    try:
        _put(root, {"content": content, "target": target, "at": time.time(), "source": source,
                    "folder": nfolder})
    except OSError as e:
        # the file says the new target, the record still has it as pending: not a tamper, but not done
        raise _Unsaved(f"record not saved after the write ({type(e).__name__})") from None
    guard.audit("ctpro_write", venue=venue, symbol=root, target=target, base=base, source=source,
                after_tamper=tampered or None)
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
