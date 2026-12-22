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
  check_disabled(venue) the reconciler's every poll: CTPro's own record of our strategies (UserStrategy,
                      else today's log) says one is off — CTPro follows that file no more (a lag, P1).

Throttle (T5 12-11, CTPro v4.1.83, its log in tests/fixtures/ctpro_t5): CTPro reads each file about once
a second and switches a strategy off for good once it sees the position go back and forth 3 times inside
30 s (it logged 1 → 2, then 2 ↔ -1 three times, as 「共 3 次變化」 and 「停用策略」); every later target is
ignored, the close to 0 included. write_target lands at most CHURN_MAX changes of any kind per
CHURN_WINDOW_S and MIN_GAP_S apart; a target that would go past that is deferred (the latest one wins)
and written once due — the reconciler's round at `deferred_dues`, a user close waits for it. A flip
lands 0 first and the other side about CHURN_WINDOW_S later (Wei 12-13).

A write is not a fill: CTPro sends it and the account read says when it is there.

B_READY: the book side (spec §13 B: every write a send of unknown fill, the widened claim, merged contract months,
the roll window — claim_step / note_rolls / rolling below, manager/reconciler._ctpro_claim, lib/portfolio._ctpro_asked)
is here, turned on by this flag once the Windows tests pass (spec §12). While False, write_target refuses — a route turned on early still
keeps every order away from the broker (routed() and refuse() work), but no target reaches CTPro — and book_on() is
False, so the book and the diff are what they were. The CTPro readers themselves (read_positions: every contract month)
run whenever a route is on, which only a machine that had the switch on has.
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

B_READY = True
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
# the brokers a new route can be set up for (_setup_cli check / verify; = runtime ctpro_local.OPEN, the shell's
# CTPRO_BROKERS): all three since Wei 12-22. A broker taken out here keeps VENUES — a route already on still refuses
# its orders, closes and switches back
OPEN = (venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC)
ROOTS = ("TXF", "MXF", "TMF")
WRITERS = ("reconciler", "flatten", "close_symbol")
SETUP = "setup"   # write_initial: the desktop's setup writes each product's file at the book, before the route is on
TAKE_BACK = "back"   # _files_to_book: 改回 takes back an entry CTPro has not made, the file at the book again
GRACE_S = 60
CTPRO_READ_S = 1.0      # T5: reads at 0.5–1.03 s gaps
MIN_GAP_S = 3.0         # every landed value is there for at least two of CTPro's reads
CHURN_WINDOW_S = 35.0   # CTPro's 30 s, plus its read lag and _replace's retries (the clocks are not CTPro's)
CHURN_MAX = 2           # CTPro disabled the strategy on the 3rd change inside its window
_now = time.time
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


CHECK_WORDS = ("：程式開著、左上角是「交易進行中」、沒有勾「模」、這個商品建了群組而且倍數 1、"
               "「策略」頁這個策略沒有被停用、帳戶區的「庫存」跟帳上一樣（對不上就別按「補」或「清」）")
# The vendor's way back (12-14, tested on ctpro-test) is on the desktop's 停用 box; this row's user wants the position
# closed now, and the sure way out is Blave closing it directly (D2 review e2 必改 2)
DISABLED_CLOSE_WORDS = ("CTPro 已停用 {name}{why}，不會照 Blave 寫的 0 送單。"
                        "要現在平，先在 CTPro 關掉「交易進行中」，再按「改由 Blave 直接平」。")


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
    venue = venue_traits.venue_of(venue)   # an account id (`capital__a2`) is its broker's route
    try:
        route = load_route()
    except (OSError, ValueError) as e:
        logging.error(f"ctpro: route unreadable ({type(e).__name__}, pid {os.getpid()}) — {venue} treated as routed")
        return venue in VENUES
    return bool(route) and route.get("on") is True and route.get("venue") == venue


def book_on(venue):
    """The book side runs for `venue`: B_READY, the route is on for its broker (routed; unreadable counts) and `venue`
    is the account CTPro trades. `venue` is the process's own book key (lib/portfolio._book_key: an exchange account id
    in an account's process). The route names a bare broker id and routed() strips the suffix, so the account is
    decided here: the owner (polls_here, accounts.owner_of), under its bare or its own suffixed id. Another account of
    the same broker (`capital__a2`) is not — its book, account read and diff are its own, and a CTPro send from it is
    refused (manager/reconciler._ctpro_place, fail-closed)."""
    broker = venue_traits.venue_of(venue)
    if not (B_READY and routed(broker) and polls_here(broker)):
        return False
    if venue == broker:
        return True
    try:
        from lib import accounts
    except ImportError:   # a suffixed id with no accounts module to name the owner: fail-closed
        return False
    return venue == accounts.owner_of(broker, strict=True)


def refuse(venue, symbol, **fields):
    venue = venue_traits.venue_of(venue)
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
    venue = venue_traits.venue_of(venue)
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
                               f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
                               f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch).")
        if intent == "entry":
            _check_reads_left(venue, fields)


ENTRY_READS_MAX = 900    # = sinopac_worker.QUERY_HARD; the snapshot's `hard` while CTPro sends (sinopac_worker.limits)


def _check_reads_left(venue, fields):
    """Today's account queries are at the worker's QUERY_HARD (永豐 only: no other snapshot has `queries`): it reads the
    account no more until midnight, so Blave would not see what CTPro does with a new entry. The direct path refuses one
    by the same count (sinopac_worker.execute). The file itself, not _read_snapshot: the count holds
    while the worker is logged out or waiting too. No file, or yesterday's: the round's own checks judge that."""
    import importlib
    from datetime import datetime
    from lib.president_contracts import TAIPEI
    try:
        acct = importlib.import_module(f"lib.account_{venue_traits.venue_of(venue)}")
        used = load_json(acct._SNAPSHOT, encoding="utf-8").get("queries") or {}
        today = str(datetime.fromtimestamp(time.time(), TAIPEI).date())
        spent = used.get("date") == today and used["total"] >= used.get("hard", ENTRY_READS_MAX)
    except Exception:
        return
    if spent:
        guard.audit("order_denied_query_budget", **fields)
        raise RuntimeError("Blave 沒送出這筆單：今天查永豐帳戶的次數快到永豐一天 1,000 次的上限，新倉先暫停到明天，平倉照樣交給 CTPro")


def _load_state(strict=False):
    """Blave's record; {} when there is none. strict: a record that is there but cannot be read raises (OSError /
    ValueError) — a caller sizing a target from it must not take it for "nothing written" (code-auditor ctpro-b B4)."""
    try:
        state = load_json(STATE_PATH, encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if strict:
            raise
        return {}
    if not isinstance(state, dict):
        if strict:
            raise ValueError("ctpro signal record is not an object")
        return {}
    return state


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
            _patch(root, hist=(_hist(row) + [[_now(), file_target(row["content"])]])[-(CHURN_MAX + 2):])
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
                  f"關掉「交易進行中」，到 CTPro 訊號資料夾刪掉 {txt} 這個資料夾，再按「關閉部位」。")
    elif kind == "stuck":
        reason = f"CTPro 訊號檔 {names} 被 Blave 以外的程式改過並暫停。請先在 CTPro 關掉「交易進行中」，" + STUCK_WORDS
    elif kind == "unchecked":
        reason = f"CTPro 訊號檔 {names} 檢查不了並暫停。請先在 CTPro 關掉「交易進行中」，" + STUCK_WORDS
    elif kind == "quarantine":
        reason = (f"CTPro 訊號資料夾出現 Blave 沒寫過的檔（{names}），{_QUARANTINE_WORDS[pick[0]['state']]}"
                  f"並暫停。請先在 CTPro 關掉「交易進行中」再檢查。")
    else:
        reason = f"CTPro 訊號檔 {names} 被 Blave 以外的程式改過，已改回並暫停。請先在 CTPro 關掉「交易進行中」再檢查。"
    return reason, pick


def _tamper_extra(pick):
    """The HALT's fields the desktop words its reason from (review-e3 必改 1): which kind, the quarantine
    state, the file names — so the app never prints this module's sentence. ctpro_left: the stray files
    still in the folder, reworded to moved once they are gone."""
    extra = {"ctpro_tamper": pick[0]["tag"], "ctpro_tamper_kind": pick[0]["kind"],
             "ctpro_files": [i["name"] for i in pick][:5]}
    if pick[0]["kind"] == "quarantine":
        extra["ctpro_state"] = pick[0]["state"]
    if pick[0].get("state") == "left":
        extra["ctpro_left"] = [i["name"] for i in pick]
    return extra


def _trip_tamper(items):
    """HALT once for everything one check found, after every put-back it could do (a HALT tripped
    earlier would refuse the later ones). Already halted: kept as is, except a reason this module wrote
    saying a stray file is still there, which is reworded once that file has been moved aside."""
    if not items:
        return
    if not guard.halted():
        reason, pick = _tamper_reason(items)
        guard.trip_halt(reason, "reconciler", **_tamper_extra(pick))
        return
    moved = {i["name"]: i for i in items if i.get("state") == "moved"}

    def all_left_moved(info):
        left = info.get("ctpro_left")
        return isinstance(left, list) and bool(left) and set(left) <= set(moved)

    info = guard.halt_info() or {}
    if all_left_moved(info):
        now = [moved[n] for n in info["ctpro_left"]]
        guard.reword_halt(_tamper_reason(now)[0], only_if=all_left_moved, ctpro_left=None,
                          **{k: v for k, v in _tamper_extra(now).items() if k != "ctpro_left"})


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


def _read_bytes(path, start=0, end=None):
    with open(path, "rb") as f:
        f.seek(start)
        return f.read() if end is None else f.read(max(0, end - start))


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


def polls_here(venue):
    """Whether this process runs the reconciler's CTPro polls on the route to `venue` (tamper, switch-off, lag,
    recovery): one process watches CTPro (spec desktop-multi-account §6.2). A process started for no account (a
    machine with one) does; on a machine with several, the reconciler of the account that owns `venue`."""
    try:
        from lib import accounts
    except ImportError:
        return True
    # strict, and read first: accounts.json there but unreadable raises (who owns the broker is not guessed — the
    # caller's round sits out: the reconciler's read fails, the polls skip, a write refuses; code-auditor int025 P3-2),
    # in a process for no account too (P3-A: the daemon's default plan at a start on a broken file)
    owner = accounts.owner_of(venue_traits.venue_of(venue), strict=True)
    me = accounts.current()
    return me is None or me == owner


def check_tamper(venue, act=True):
    """Every product file that is not what this module wrote (changed, removed, not a Blave line, or one
    it never wrote that holds a position) and every other Blave_*.txt in the folder: HALT (restored or
    set aside, never deleted). One product's error never stops the others. Returns what was hit.
    act=False (the reconciler's every poll, also while a hold or the restart stop keeps rounds from
    running): no temp sweep, no re-record, and the busy limit counts time, not polls. A line is still put
    back when _restore_ok (its gates refuse it during the restart stop or after a HALT) and a stray file
    is still set aside, except during the restart stop — the poll runs first, so a safe put-back skipped
    here would never happen."""
    venue = venue_traits.venue_of(venue)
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
    """Replace one product's record row, the others re-read under the lock. Raises OSError. A `_span` (folder, target,
    source) in `row`: its span comes from the record as it is under the lock (_span_after) — a claim that closed the
    segment while the write ran is not undone by the row the write read before it (code-auditor ctpro-b B8)."""
    with _state_lock():
        state = _load_state()
        row = dict(row)
        spec = row.pop("_span", None)
        if spec:
            now = state.get(root) if isinstance(state.get(root), dict) else {}
            row.update(_span_after(now, *spec))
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
    venue = venue_traits.venue_of(venue)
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
    if not polls_here(venue):
        # the one write point checks the account: a process started for another account of this broker (BLAVE_ACCOUNT
        # set, not accounts.owner_of) would set the owner's target — a close from it would flatten the owner's product
        # (code-auditor int025 P2-2). Nothing written
        guard.audit("order_denied_ctpro_not_owner", venue=venue, symbol=root, target=target, source=source)
        raise RoutedToCTPro(venue, root)
    folder = _folder(route)
    deadline = _now() + CHURN_WINDOW_S + MIN_GAP_S + 5
    while True:
        try:
            with _root_lock(root):
                res = _write_locked(venue, root, target, base, source, lots_cap, folder)
        except (_LockBusy, _Unsaved, _ReadBusy) as e:
            _failed(venue, root, target, source, e)
        if not res.get("deferred") or source not in USER_CLOSES:
            return res
        # the user's close holds the HALT close pass in this process only: it waits here (outside the
        # product's lock, which check_tamper needs) rather than leave the 0 to the reconciler
        if _now() >= deadline:
            _failed(venue, root, target, source, _Deferred(f"still deferred at {res['due']:.0f}"))
        _sleep(max(0.0, min(res["due"], deadline) - _now()))


class _Unsaved(OSError):
    pass


class _Deferred(OSError):
    pass


def _hist(row):
    """[[landed at, target], …] of the position changes this module wrote, oldest first."""
    h = row.get("hist") if isinstance(row, dict) else None
    out = []
    for e in h if isinstance(h, list) else []:
        try:
            out.append([float(e[0]), int(e[1])])
        except (TypeError, ValueError, IndexError):
            continue
    return out


def churn_due(hist, shown, target, now):
    """None when CTPro may see `shown` → `target` now, else the time it may. Counts every change of the
    position, not only a turn: T5's log shows CTPro counting CHURN_MAX + 1 changes back and forth (the
    1 → 2 before them left out), and a one-way run (1 → 2 → 3) alone is not measured. A move away from 0 leaves the window's last change
    free, so a close is never the one waiting a full window behind two entries. A time over a window
    ahead of `now` (the clock went back) is dropped: kept, it would hold every write until the clock
    caught up."""
    times = sorted(t for t, _ in hist if -CHURN_WINDOW_S <= now - t < CHURN_WINDOW_S)
    due = []
    if times and now - times[-1] < MIN_GAP_S:
        due.append(times[-1] + MIN_GAP_S)
    cap = CHURN_MAX - 1 if "entry" in legs(shown, target) else CHURN_MAX
    if len(times) >= cap:
        due.append(times[len(times) - cap] + CHURN_WINDOW_S)
    due = max(due) if due else None
    return due if due is not None and due > now else None


def _defer(venue, root, row, target, base, source, due, content):
    """The target waits for `due`; the latest one replaces any earlier one. A user close drops the
    reconciler's (the close is the one that lands). Raises _Unsaved: a deferral not on record would
    never be written."""
    old = row.get("deferred") if isinstance(row.get("deferred"), dict) else {}
    rec = None if source in USER_CLOSES + (TAKE_BACK,) else {"target": target, "base": base, "due": due, "source": source}
    if old.get("target") != target or old.get("due") != due or rec is None:
        try:
            _patch(root, deferred=rec)
        except OSError as e:
            raise _Unsaved(f"deferral not saved ({type(e).__name__})") from None
        if old.get("target") != target:
            guard.audit("ctpro_deferred", venue=venue, symbol=root, target=target, source=source,
                        wait_s=round(due - _now(), 1))
    return {"written": False, "deferred": True, "due": due, "content": content}


def deferred_dues():
    """The due times of every deferred reconciler target (none: [], also with no route). Read only."""
    if not os.path.exists(ROUTE_PATH):
        return []
    due = []
    for row in _load_state().values():
        d = row.get("deferred") if isinstance(row, dict) else None
        if isinstance(d, dict):
            try:
                due.append(float(d["due"]))
            except (KeyError, TypeError, ValueError):
                continue
    return sorted(due)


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
        # an entry taken back moves nothing: the account was just read at the book (_files_to_book)
        _gates(venue, root, base if now is None or source == TAKE_BACK else now, target, source)
    content = line(root, target, max_lots(venue, root) if lots_cap is None else lots_cap)
    mine = row.get("content") if _recorded(row, folder) else None
    if current == content and not tampered:
        # a deferral for another target stays until its due: a flip's close leg finding the 0 already
        # there must not drop the entry leg's waiting target
        d = row.get("deferred") if isinstance(row.get("deferred"), dict) else None
        done = d is not None and (d.get("target") == target or _now() >= float(d.get("due") or 0))
        if row.get("failed_since") or done:
            try:
                _patch(root, failed_since=None, failed_target=None, **({"deferred": None} if done else {}))
            except OSError:
                pass
        return {"written": False, "content": content}
    shown = base if now is None else now
    hist = _hist(row) if _recorded(row, folder) else []
    # an entry taken back across 0 needs no 0 in between: CTPro holds the target already
    if source != TAKE_BACK and shown and target and (shown > 0) != (target > 0):
        # a flip never lands in one write: 0 first, the other side once an entry from 0 is due
        due = churn_due(hist, shown, 0, _now())
        if due is not None:
            return _defer(venue, root, row, target, base, source, due, content)
        _write_locked(venue, root, 0, base, source, lots_cap, folder)
        return _write_locked(venue, root, target, base, source, lots_cap, folder)
    due = churn_due(hist, shown, target, _now()) if target != shown else None
    if due is not None:
        return _defer(venue, root, row, target, base, source, due, content)
    # recoverable order: the target about to be written is on record first, so a writer killed after the
    # file landed leaves a file check_tamper knows (pending), never one it would "restore" over
    nfolder = _norm_folder(folder)
    # the change goes into hist before the write: a write that lands with its record unsaved still counts
    # (one that fails counts too — over, never under, what CTPro saw)
    if target != shown:
        hist = (hist + [[_now(), target]])[-(CHURN_MAX + 2):]
    try:
        _patch(root, content=mine, pending=content, folder=nfolder, hist=hist)   # an open failure clock stays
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
    if target != shown:
        hist[-1] = [_now(), target]   # the change dates from when the file landed: a slow replace counts late
    try:
        _put(root, {"content": content, "target": target, "at": time.time(), "source": source,
                    "folder": nfolder, "hist": hist, "_span": (folder, target, source)})
    except OSError as e:
        # the file says the new target, the record still has it as pending: not a tamper, but not done
        raise _Unsaved(f"record not saved after the write ({type(e).__name__})") from None
    guard.audit("ctpro_write", venue=venue, symbol=root, target=target, base=base, source=source,
                after_tamper=tampered or None)
    logging.info(f"ctpro: {signal_name(root)}.txt → {target} ({source})")
    return {"written": True, "content": content}


def _span_after(row, folder, target, source):
    """The record's span after a write of `target`: [lowest, highest] target written since the account last
    matched the book at the file (claim_step closes it). The setup's write opens none (it is the account);
    the odd-read count and the HALT mark of a segment stay with it."""
    if source == SETUP or not _recorded(row, folder):
        return {}
    keep = {k: row[k] for k in ("odd", "halted_at", "reminded_at", "roll_short") if k in row}
    span = row.get("span")
    if not (isinstance(span, list) and len(span) == 2):
        return {"span": [target, target], **keep}
    return {"span": [min(int(span[0]), target), max(int(span[1]), target)], **keep}


# CTPro's own files, read only. T5 12-11's copies (tests/fixtures/ctpro_t5): UserStrategy is a .NET DataSet,
# one <ST_Strategy> per strategy with the fields as child elements (the name in <策略>); the log is a DataSet,
# one <Log> per entry, the text in <訊息> on one line, ending in </NewDataSet> with no newline — so CTPro
# rewrites it whole rather than appending (推, from the shape). Attributes are read as well.
CTPRO_HOME = r"C:\Program Files\CTPro"
USER_STRATEGY_PATH = CTPRO_HOME + r"\DB\UserStrategy"
LOG_DIR = CTPRO_HOME + r"\Log"
STATUS_FIELD, NOTE_FIELD = "狀態Status", "狀態備註"
_DISABLED_RE = re.compile(r"停用策略\s*[:：]\s*(Blave_(?:TXF|MXF|TMF))(?![A-Za-z0-9_])")
# CTPro reading a strategy's file (T5: 「策略[讀檔]:Blave_TMF，價格:0 ，部位:2」). A switched-off strategy is read no more,
# so one of these after the switch-off is the proof it follows the file again — UserStrategy's Status alone is not
# (a strategy deleted and imported under the same name stays off for CTPro; what its DB then says is unmeasured)
_READ_RE = re.compile(r"策略\[讀檔\]\s*[:：]\s*(Blave_(?:TXF|MXF|TMF))(?![A-Za-z0-9_])")
DB_MAX_BYTES = 5 << 20
LOG_MAX_READ = 1 << 20
_WATCH = "_watch"


def _codec(head):
    """An XML file's codec from its first bytes: a BOM, else the declaration's encoding; None: neither."""
    import codecs
    for bom, codec in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16")):   # .NET writes LE
        if head.startswith(bom):
            return codec
    m = re.match(rb"<\?xml[^>]*encoding=.([A-Za-z0-9_.-]+)", head[:200])
    if m:
        try:
            return codecs.lookup(m.group(1).decode("ascii")).name
        except LookupError:
            pass
    return None


def _decode(raw, codec):
    """`codec`, or with none known UTF-8 if the bytes are UTF-8, else Big5 (cp950: a zh-TW Windows)."""
    if codec:
        return raw.decode(codec, errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp950", errors="replace")


def strategy_status(raw):
    """{strategy name: (on, note)} for Blave's names in UserStrategy's bytes; None when it does not parse.
    A record is any element carrying 狀態Status; its name is whichever field equals a Blave name."""
    import xml.etree.ElementTree as ET
    text = _decode(raw, _codec(raw))
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None   # a CTPro DB has none; an entity is the one way ElementTree is made to blow up
    text = re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", text)
    try:
        tree = ET.fromstring(text)
    except ET.ParseError:
        return None
    names = {signal_name(r) for r in ROOTS}
    out = {}
    for el in tree.iter():
        fields = {k.split("}")[-1]: v for k, v in el.attrib.items()}
        for ch in el:
            if len(ch) == 0:
                fields.setdefault(ch.tag.split("}")[-1], ch.text or "")
        status = str(fields.get(STATUS_FIELD, "")).strip().lower()
        if status not in ("true", "false"):
            continue
        for v in fields.values():
            if str(v).strip() in names:
                out[str(v).strip()] = (status == "true", str(fields.get(NOTE_FIELD) or "").strip())
    return out


def _read_db(path):
    try:
        if os.path.getsize(path) > DB_MAX_BYTES:
            return None
        return strategy_status(read_retry(_read_bytes, path))
    except OSError:
        return None


def _log_file(log_dir, now):
    day = time.strftime("%Y%m%d", time.localtime(now))
    for name in (day, day + ".xml"):
        p = os.path.join(log_dir, name)
        if os.path.isfile(p):
            return p
    return None


def _scan_log(path, offset):
    """(names CTPro logged as disabled, names it logged reading, the new offset) in `path` from `offset`: whole lines only (the one
    being written, and the closing </NewDataSet> a rewrite moves down (推), are read next time), at
    most LOG_MAX_READ (older lines are skipped; UserStrategy keeps the state)."""
    size = os.path.getsize(path)
    if offset > size:
        offset = 0   # a new file under the same name
    codec = _codec(read_retry(_read_bytes, path, 0, 200))
    wide = codec == "utf-16"
    start = max(offset, size - LOG_MAX_READ)
    if wide:
        start -= start % 2
        start = max(start, 2)   # the BOM
    chunk = read_retry(_read_bytes, path, start, size)
    nl = b"\n\x00" if wide else b"\n"
    if start > offset:
        # skipped ahead mid-line (maybe mid-character): start after the first whole line break
        cut = chunk.find(nl)
        while wide and cut >= 0 and cut % 2:
            cut = chunk.find(nl, cut + 1)
        if cut < 0:
            return set(), set(), start
        chunk, start = chunk[cut + len(nl):], start + cut + len(nl)
    end = chunk.rfind(nl)
    while wide and end > 0 and end % 2:
        end = chunk.rfind(nl, 0, end)
    if end < 0:
        return set(), set(), start
    chunk = chunk[:end + len(nl)]
    text = _decode(chunk, "utf-16-le" if wide else codec)
    # a read logged before a switch-off in the same chunk is not after it: only reads past a name's last off line count
    read = set()
    for m in _READ_RE.finditer(text):
        last_off = max((d.start() for d in _DISABLED_RE.finditer(text) if d.group(1) == m.group(1)), default=-1)
        if m.start() > last_off:
            read.add(m.group(1))
    return set(_DISABLED_RE.findall(text)), read, start + len(chunk)


def check_disabled(venue):
    """CTPro switched off a strategy Blave writes (its anti-churn guard, or anyone): CTPro follows that file
    no more, so its target is a lag from now on (spec §5.5, straight to P1). UserStrategy decides; today's
    log counts only for a name UserStrategy does not show (missing, unreadable). One report per time off:
    a name stays reported until UserStrategy shows it on again and today's log shows CTPro reading its file since. Paths from the route (`ctpro_user_strategy`,
    `ctpro_log_dir`), read only. Returns the newly off: [{root, name, note, by, since, target}]."""
    venue = venue_traits.venue_of(venue)
    if not B_READY:
        return []
    try:
        route = load_route()
    except (OSError, ValueError):
        return []
    if not route or route.get("on") is not True or route.get("venue") != venue:
        return []
    db = _read_db(route.get("ctpro_user_strategy") or USER_STRATEGY_PATH) or {}
    now = _now()
    with _state_lock():
        state = _load_state()
        watch = state.get(_WATCH) if isinstance(state.get(_WATCH), dict) else {}
        off = dict(watch.get("off") or {})
        logged, read, path, offset = set(), set(), watch.get("log"), int(watch.get("offset") or 0)
        today = _log_file(route.get("ctpro_log_dir") or LOG_DIR, now)
        if path != today:
            try:
                if path and os.path.isfile(path):
                    d, r, _ = _scan_log(path, offset)   # the rest of yesterday's file
                    logged, read = logged | d, read | r
            except OSError:
                pass
            path, offset = today, 0
        try:
            if path:
                hits, reads, offset = _scan_log(path, offset)
                logged, read = logged | hits, read | reads
        except OSError:
            pass
        new, back = [], []
        for root in ROOTS:
            name = signal_name(root)
            if name in db:
                is_off, note, by = not db[name][0], db[name][1], "db"
            else:
                is_off, note, by = name in logged or name in off, (off.get(name) or {}).get("note", ""), "log"
            if is_off and name not in off:
                row = state.get(root) if isinstance(state.get(root), dict) else {}
                off[name] = {"since": now, "note": note, "by": by}
                new.append({"root": root, "name": name, "note": note, "by": by, "since": now,
                            "target": row.get("target")})
            elif name in off:
                # back on = UserStrategy says on AND CTPro logged reading the file since the switch-off (kept across polls:
                # the two may land in different rounds). Status alone is no proof (code-auditor ctpro-e-part1 必改 5)
                if name in read and not (off[name] or {}).get("read"):
                    off[name] = {**(off[name] or {}), "read": True}
                if not is_off and (off[name] or {}).get("read"):
                    del off[name]
                    back.append(root)
        if {"off": off, "log": path, "offset": offset} != watch:
            state[_WATCH] = {"off": off, "log": path, "offset": offset}
            _save_state(state)
    for n in new:
        guard.audit("ctpro_disabled", venue=venue, symbol=n["root"], note=n["note"], by=n["by"],
                    target=n["target"])
        logging.error(f"ctpro: CTPro switched {n['name']} off ({n['note'] or n['by']}) — it follows the file no more")
    for root in back:
        guard.audit("ctpro_enabled", venue=venue, symbol=root)
    return new


def off_record():
    """{name: {since, note, by}} of the strategies check_disabled last saw off (its record, not CTPro's files).
    No record = none. Raises OSError / ValueError when the record is there but unreadable: the caller must not
    take that for "all back on" (it would end a P1 that still holds)."""
    try:
        state = read_retry(load_json, STATE_PATH, encoding="utf-8")
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError("ctpro signal record is not an object")
    watch = state.get(_WATCH)
    off = (watch.get("off") if isinstance(watch, dict) else None) or {}
    return {k: (v if isinstance(v, dict) else {}) for k, v in off.items()} if isinstance(off, dict) else {}


def off_names():
    """off_record's names."""
    return set(off_record())


def disabled_row(r):
    """An order_errors row saying CTPro switched a strategy off — the desktop's own test (renderer trCtproOff,
    main p1CtproOff): kind ctpro_off, or ctpro_lag with why ctpro_disabled."""
    return isinstance(r, dict) and (r.get("kind") == "ctpro_off"
                                     or (r.get("kind") == "ctpro_lag" and r.get("why") == "ctpro_disabled"))


def disabled_words(item):
    """The order_errors text for check_disabled's item."""
    why = f"（{item['note']}）" if item.get("note") else ""
    return (f"CTPro 停用了 {item['name']}{why}。之後它不會照 Blave 改的口數下單。"
            f"請到 CTPro「策略」頁查看並核對 {item['root']} 部位。畫面上的開關可能仍顯示開著。")


# manager/reconciler._CAPITAL_OPTION_RE (tests/check_ctpro_book.py pins the two equal): a TX option is no future
_OPTION_RE = re.compile(r"^TX[O1245UVXYZ]\d{3,6}[A-X]\d$")
_MONTH_CODE_RE = re.compile(r"^(TXF|MXF|TMF)[A-L]\d$")


def account_net(rows, root):
    """Signed lots of `root` across every contract month in an account lib's get_positions() (read_positions).
    A row that looks like a TW index future (TX / MTX / TM, TXF / MXF / TMF) but is no contract this can
    place raises: read as 0 it would be a close that never happened (code-auditor ctpro-e-023 V1 — 群益's
    short code TM02)."""
    from lib.account_capital import _FUT_RE
    if isinstance(rows, dict):
        rows = [{"symbol": k, **(v if isinstance(v, dict) else {})} for k, v in rows.items()]
    capital = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}
    net = 0
    for r in rows or []:
        sym = str(r.get("symbol") or "").strip().upper()
        m = _FUT_RE.match(sym)
        if m:
            of = capital[m.group(1)]
        elif sym in ROOTS or _MONTH_CODE_RE.match(sym):
            of = sym[:3]
        elif sym.startswith(("TX", "MTX", "TM", "MXF")) and not _OPTION_RE.match(sym):
            raise ValueError(f"ctpro: account row {sym[:12]!r} is no TXF / MXF / TMF contract this reads — "
                             f"not taken as 0")
        else:
            continue
        if of != root:
            continue
        size = int(round(float(r.get("size") or 0)))
        net += size if r.get("side") == "long" else -size if r.get("side") == "short" else 0
    return net


def read_positions(acct, env):
    """`acct.get_positions` with every contract month of a root counted (merge_months): CTPro rolls months
    itself, so a month the calendar would call the user's is CTPro's roll, and two months at once is a roll
    in flight — neither may read as 0 or fail the read."""
    return acct.get_positions(env, merge_months=True)


# ── Is this read after the write? ──────────────────────────────────────────────────────────────────────────
# A worker's snapshot is up to 60 s old (群益 / 統一), up to 15 minutes for 永豐: a read that began before the file was
# written says nothing about what CTPro did with it. Whoever turns a read into "closed", "back to Blave" or a finished
# segment asks here first (code-auditor ctpro-open-sinopac P1-2).
SETTLE_S = 20          # = the TW vaults' ORDER_SETTLE_S: a read that starts sooner may still miss the last fill
BACK_WAIT_S = 100       # 改回's two reads together (the account, then again after a file was taken back), inside the same 120 s
FRESH_WAIT_S = 75      # one 60 s worker poll and its query, inside the runtime's 120 s (ctpro_local.LIB_TIMEOUT_S)
REASK_S = 30           # an ask still unanswered is repeated no sooner: 群益 / 統一 count 20 s from the last one


class NoFreshRead(RuntimeError):
    """The worker made no read that began late enough: what the account holds now is not known."""


def read_account(acct, env):
    """(read_positions, when the worker's read of the broker began). The time first, the positions after: a snapshot
    replaced in between only makes the time older. None when the snapshot does not say (an old worker) — read_at is no
    stand-in, the read may have begun long before it."""
    snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else None
    began = snap.get("query_started_at") if isinstance(snap, dict) else None
    began = float(began) if isinstance(began, (int, float)) and began > 0 else None
    return read_positions(acct, env), began


def read_since(began, since):
    """A read that began at `began` can be judged for a file written at `since` (None: nothing was written)."""
    return since is None or (began is not None and began >= since + SETTLE_S)


def judges(began, since):
    """A read that began at `began` says what the account holds now, for a file written at `since`."""
    return read_since(began, since) or _shut_since(began)


def written_at(root, setup=True):
    """When `root`'s file was last written, None when Blave has no record of a write; an unreadable record is "just now".
    setup=False: the setup's own write left out (it is the account's lots, CTPro sends nothing on it)."""
    now = time.time()
    try:
        row = _load_state(strict=True).get(root)
    except (OSError, ValueError):
        return now
    at = row.get("at") if isinstance(row, dict) else None
    if not isinstance(at, (int, float)) or (not setup and row.get("source") == SETUP):
        return None
    return min(float(at), now)   # a clock set back: from now on, not once it catches up


def _asker(refresh):
    """ask(began): one refresh request per read — again once a newer read is there, or after REASK_S. Asking on every
    poll would keep 群益 / 統一 from ever reading early (their worker waits 20 s after the last ask)."""
    seen = {"began": None, "at": None}

    def ask(began):
        now = time.monotonic()
        if refresh is None or (seen["at"] is not None and began == seen["began"] and now - seen["at"] < REASK_S):
            return
        seen.update(began=began, at=now)
        try:
            refresh()
        except Exception:
            pass
    return ask


def refresh_flag(venue):
    """The file that asks `venue`'s worker for an early read (= the order libs' own; not imported here: this module is
    no caller of theirs, tests/check_ctpro_route.py S1)."""
    return os.path.join(_WS, "state", f"{venue_traits.venue_of(venue)}_refresh")


REFRESH_CLOSE = "close"   # = sinopac_worker.REFRESH_CLOSE


def request_refresh(venue, close=False):
    """Ask `venue`'s worker for an early read. It reads by its own rules: 永豐's daily query limits stay the worker's.
    `close`: a close, an exit CTPro has not made or the hand-over waits for it — 永豐's worker stops that one last."""
    try:
        with open(refresh_flag(venue), "w", encoding="utf-8") as f:
            f.write(REFRESH_CLOSE if close else "")
        os.utime(refresh_flag(venue), None)   # 群益 / 統一 time the read from the mtime
    except OSError:
        pass


REREAD_EVERY_S = 60       # an early read of the account at most this often …
REREAD_FOR_S = 900        # … and only this long after a target was written: ≤ 15 of them per write
REREAD_BELOW = 700        # … while the day is under this many queries (= the worker's QUERY_SOFT; the snapshot's
                          # `soft` while CTPro sends, sinopac_worker.limits)


def reread_due(venue, acct, env, now=None):
    """A worker that reads the account every 5–15 minutes (永豐, to stay inside its daily queries) should read now:
    a file Blave wrote in the last REREAD_FOR_S is not in the account yet, or no read began since. Without it 沒跟上 and
    the book wait for the schedule (code-auditor ctpro-open-sinopac P1-1). Never for a worker that reads every minute,
    is logged out, or is past REREAD_BELOW; the worker's own limits apply to the read all the same."""
    now = time.time() if now is None else now
    snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else None
    if not isinstance(snap, dict) or snap.get("maintenance") or not (snap.get("poll_s") or 0) > REREAD_EVERY_S:
        return False
    count, began = snap.get("queries") or {}, snap.get("query_started_at")
    used = count.get("total")
    if not isinstance(used, int) or used >= count.get("soft", REREAD_BELOW) or not isinstance(began, (int, float)) \
            or now - began < REREAD_EVERY_S:
        return False
    waiting = {r: x for r, x in _load_state().items() if r in ROOTS and isinstance(x, dict)
               and isinstance(x.get("target"), int) and isinstance(x.get("at"), (int, float))
               and SETTLE_S <= now - x["at"] <= REREAD_FOR_S}
    if not waiting or market_shut():
        return False
    if any(not read_since(began, x["at"]) for x in waiting.values()):
        return True
    rows = read_positions(acct, env)
    return any(account_net(rows, r) != x["target"] for r, x in waiting.items())


EXIT_READS_S = (65, 360, 720)   # past the day's second line: the reads left for an exit, this long after it was written —
                               # the third is past the 10 minutes 沒跟上's P1 counts


def exit_read_due(venue, acct, env, now=None):
    """Past `hard` (永豐's worker reads nothing by itself until midnight): an exit Blave wrote is still off the account and
    one of its EXIT_READS_S has come with no read since. Counted again from each open while it stays off — CTPro sends a
    queued one then. An entry gets none: past `hard` none is written."""
    from lib import tw_clock
    now = time.time() if now is None else now
    snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else None
    count = snap.get("queries") if isinstance(snap, dict) else None
    if not isinstance(count, dict) or count.get("total", 0) < count.get("hard", ENTRY_READS_MAX) or market_shut():
        return False
    began, rows = float(snap.get("query_started_at") or 0), None
    for root, x in _load_state().items():
        if root not in ROOTS or not isinstance(x, dict) or not isinstance(x.get("target"), int) \
                or not isinstance(x.get("at"), (int, float)):
            continue
        since = max(float(x["at"]), now - 4 * 86400)
        opened = tw_clock.next_open(since)
        while opened <= now:
            since, opened = opened, tw_clock.next_open(opened)
        due = [s for s in EXIT_READS_S if s <= now - since]
        if not due or now - since > REREAD_FOR_S or began >= since + due[-1]:
            continue
        rows = read_positions(acct, env) if rows is None else rows
        held, target = account_net(rows, root), x["target"]
        if held == target and read_since(began, x["at"]):
            continue
        if any("reduce" in legs(lots, target) for lots in (held, *(x.get("span") or []))):
            return True
    return False


RECOUNT_FOR_S = 300       # a count still open this long after its first read is left to the schedule


def recount_due(acct, now=None):
    """(root, since, reads) of an odd read claim_step is counting that the next read is due for: the account did not match
    once, and the ODD_READS over ODD_MIN_S that settle it are asked for now, not waited for at 永豐's 5–15 minutes. None:
    nothing to ask, the last read is not judged yet, not 永豐 (no other snapshot has `queries`), or its day is spent."""
    now = time.time() if now is None else now
    snap = acct._read_snapshot() if hasattr(acct, "_read_snapshot") else None
    count = snap.get("queries") if isinstance(snap, dict) else None
    if not isinstance(count, dict) or count.get("total", 0) >= count.get("hard", ENTRY_READS_MAX):
        return None
    began = float(snap.get("query_started_at") or 0)
    for root, row in _load_state().items():
        odd = row.get("odd") if root in ROOTS and isinstance(row, dict) else None
        reads = odd.get("reads") if isinstance(odd, dict) else None
        if not reads or began > reads[-1]:
            continue
        since = float(odd.get("since") or reads[0])
        if len(reads) >= ODD_READS and reads[-1] - since >= ODD_MIN_S:
            continue
        if ODD_MIN_S * min(len(reads), ODD_READS - 1) / (ODD_READS - 1) <= now - since <= RECOUNT_FOR_S:
            return root, since, len(reads)
    return None


def _shut_since(began):
    """The market has been shut since before a read that began at `began`, by the weekly session table: nothing filled
    after it, so it is the account now however late the file was written. 統一 and 永豐 are logged out then and read
    nothing until the next session, after one read past 13:45."""
    if began is None or not market_shut():
        return False
    try:
        from lib import tw_clock
        now = time.time()
        off = tw_clock.skew(now) or 0
        start = began - SETTLE_S - off
        return not tw_clock.in_session(start) and tw_clock.next_open(start) > now - off
    except Exception:
        return False


# ── The book side (spec §5.3, §5.4; B_READY) ───────────────────────────────────────────────────────────────
# A write is a send whose fill is unknown: the record's `span` is every target written since the account last
# matched the book at the file. Each reconcile round's account read (the root's months added) settles it:
#   account = book                → nothing moved (book = file: the segment closes; else CTPro has not sent yet —
#                                   the lag check times it, nothing is cleared or written again)
#   between the book and the span → CTPro filled that far: the book moves there (ctpro_fill_adopted)
#   anything else                 → with a segment open: unexplained, ODD_READS reads over ODD_MIN_S → HALT;
#                                   none open: short of the book → the two-read write-off (note_account_short)
#                                   after the same ODD_READS / ODD_MIN_S, beyond it → the user's, left alone
# Never inside a roll window (rolls below): a roll reads 1 → 0 → 1 (先平後開) or two months at once.
ODD_READS = 3          # = manager/reconciler.PENDING_SENT_MAX_READS
ODD_MIN_S = 60         # the readings that count span at least this long: a worker snapshot is up to 60 s old,
                       # so a roll's one transient read, at any time of day, never reaches a write-off or a HALT
CLOSE_OWN_S = 300      # = manager/reconciler._CTPRO_LAG_CLOSE_S: a user close books its own 0 (zero_ledger_symbols)


def recorded_targets(venue):
    """{root: lots} the files ask CTPro for, per Blave's record for the route's folder (read only); {} with no
    route on for `venue`. Raises (OSError / ValueError) when the route or the record is there but cannot be read: the
    caller holds TXF / MXF / TMF that round rather than size a target off the book (code-auditor ctpro-b B4)."""
    route = load_route()
    if not route or route.get("on") is not True or route.get("venue") != venue:
        return {}
    folder = route.get("folder")
    state = _load_state(strict=True)
    out = {}
    for root in ROOTS:
        row = state.get(root)
        if _recorded(row, folder) and isinstance(row.get("target"), int):
            out[root] = row["target"]
    return out


def _between(a, lo, hi):
    return min(lo, hi) <= a <= max(lo, hi)


def short_of(book, held):
    """`held` is less of the book's side than the book (closer to 0, 0, or the other side)."""
    return (book > 0 and held < book) or (book < 0 and held > book)


def claim_step(book, row, held, read_began, rolling=False, settling=False):
    """One root's verdict on one account read (pure; the reconciler acts on it). `row` = the record's row
    (target, span, at, source, odd, halted_at, roll_short). Returns (verdict, fields to patch on the row), verdict one of:
      idle / settled / wait     nothing moved (settled: the segment closes — on a read SETTLE_S after the last write only)
      adopt                     the book moves to `held`
      own_close                 a user close's own 0 inside CLOSE_OWN_S: the close books it
      roll                      a roll window: nothing judged, nothing counted (a short here is marked roll_short)
      roll_lag                  short since a roll, after its window: CTPro 沒跟上 times it, the settlement books it
      settling                  a book month past its settlement: lib/portfolio._settle_ctpro_months decides
      counting                  odd, not ODD_READS over ODD_MIN_S yet
      short                     short of the book, counted: the two-read write-off may run
      unexplained               odd with a segment open, counted: HALT (once per reading)
      halted                    the same reading a HALT was tripped for"""
    target = row.get("target") if isinstance(row.get("target"), int) else book
    span = row.get("span") if isinstance(row.get("span"), list) and len(row.get("span")) == 2 else None
    # every target of the segment is the book's: nothing is in flight, only its settle has not passed — short of the book
    # now is the user's own close, not CTPro's
    open_ = target != book or (span is not None and span != [book, book])
    lo = min([book, target] + (span or []))
    hi = max([book, target] + (span or []))
    clear = {"odd": None, "halted_at": None, "reminded_at": None}
    at = row.get("at")
    # the segment ends on a read that shows the last write only: an older one at the target may just not show yet what
    # CTPro did before it (1 written, filled, 0 written: a flat read from before the fill)
    late = read_since(read_began, at if isinstance(at, (int, float)) else None)
    if held == book:
        clear["roll_short"] = None
        if book == target and (late or span is None):
            return ("settled" if span is not None else "idle"), dict(clear, span=None)
        return "wait", clear
    if (row.get("source") in USER_CLOSES and isinstance(at, (int, float))
            and read_began - at < CLOSE_OWN_S):
        return "own_close", clear
    if rolling:
        # a short first read inside a roll (先平後開 with its open leg refused) stays a lag after the window, never a
        # write-off: the settlement decides it (spec §5.4 rules 3, 4)
        return "roll", ({"roll_short": float(read_began)} if short_of(book, held) and not open_
                        and not row.get("roll_short") else {})
    if open_ and _between(held, lo, hi):
        return "adopt", dict(clear, span=None, roll_short=None) if held == target and late else dict(clear, roll_short=None)
    if settling and short_of(book, held):
        return "settling", clear
    if row.get("roll_short") and not open_ and short_of(book, held):
        return "roll_lag", clear
    # the other side of 0 from the book is never a manual close to write off: unexplained, in flight or not (B2); more
    # than the book with nothing in flight is exposure nobody asked for: the same count and HALT (Wei 12-18)
    kind = "short" if not open_ and short_of(book, held) and not (book and held and (book > 0) != (held > 0)) \
        else "unexplained"
    odd = row.get("odd") if isinstance(row.get("odd"), dict) and row["odd"].get("kind") == kind else None
    reads = sorted(set((odd or {}).get("reads") or []) | {float(read_began)})[-(ODD_READS + 2):]
    since = float((odd or {}).get("since") or read_began)
    fields = {"odd": {"kind": kind, "since": since, "reads": reads}}
    if len(reads) < ODD_READS or read_began - since < ODD_MIN_S:
        return "counting", fields
    if kind == "unexplained" and row.get("halted_at") == held:
        return "halted", fields
    if kind == "unexplained":
        fields["halted_at"] = held
    return kind, fields


def patch_judged(root, judged_target, fields):
    """claim_step's fields onto the row — only while the row still holds the target that was judged (a write
    in between opened or moved the segment; that is judged next read)."""
    if not fields:
        return False
    with _state_lock():
        state = _load_state()
        row = dict(state.get(root) if isinstance(state.get(root), dict) else {})
        if row.get("target") != judged_target:
            return False
        for k, v in fields.items():
            if v is None:
                row.pop(k, None)
            else:
                row[k] = v
        state[root] = row
        _save_state(state)
    return True


def manual_add(book, held, open_):
    """Nothing in flight and more of the book's side than the book: lots the user added by hand (or CTPro over-sent) —
    CTPro mode keeps no lots of the user's on a product it sends for (code-auditor ctpro-b R3-1)."""
    return not open_ and held != 0 and (book == 0 or (book > 0) == (held > 0)) and abs(held) > abs(book)


def unexplained_words(venue, root, book, held, lo, hi, reads, en=False, added=False, months=1):
    """The HALT reason of an unexplained reading (§5.3, §5.8). The api keeps 200 characters of a halt reason.
    `added`: more of its own side than every target written (a manual add, or CTPro over-sending) — counted from the
    farthest target on that side (far), the same figure and the same steps as the hourly reminder (UX audit F4); no
    「關掉交易進行中」: CTPro sends nothing for a position the user changed while its signal stays (12-18 log: 部位異常 is
    filled only by a 補 click; spec T6/T7), so there is nothing to switch back on later (F1). `months` > 1: the account
    shows two contract months (a roll at a time no window knew, most likely)."""
    name, app = {VENUES[0]: ("群益", "群益下單軟體"), VENUES[1]: ("統一", "統一 app "),
                 VENUES[2]: ("永豐", "永豐 app ")}.get(venue, (venue, venue))
    far = hi if held > 0 else lo
    if en:
        en_name = {"群益": "Capital", "統一": "President", "永豐": "SinoPac"}.get(name, name)
        if added:
            return (f"{en_name} {root}: account {held:+d}, target {far:+d}. CTPro mode keeps no lots of your own. All "
                    f"trading paused, including exits and stops. Close the extra {abs(held - far):d} at the broker, then "
                    f"press Start Trading.")
        two = " Two months held, possibly mid-roll." if months > 1 else ""
        # the book is inside lo..hi (both the book and every target written): not repeated, the line fits 200
        asked = f"{lo:+d}" if lo == hi else f"{lo:+d} to {hi:+d}"
        return (f"{en_name} {root}: holds {held:+d}, asked {asked}.{two} All trading "
                f"paused. Turn off “交易進行中” (trading on) in CTPro, check {root}, turn it back on, then press Start Trading.")
    if added:
        return (f"{name} {root} 帳上 {held:+d} 口，目標 {far:+d} 口。CTPro 模式不能留自己的口數。"
                f"自動下單已全部暫停，平倉與停損也不會送。請到{app}平掉多的 {abs(held - far):d} 口，再按「啟動下單」。")
    told = f"{lo:+d}" if lo == hi else f"{lo:+d} 到 {hi:+d}"
    two = "帳上同時有兩個月份，可能是 CTPro 換倉還沒換完。" if months > 1 else ""
    return (f"{name} {root} 帳上 {held:+d} 口，Blave 帳本 {book:+d} 口、寫給 CTPro 的是 {told} 口，讀了 {reads} 次都對不上。{two}"
            f"自動下單已全部暫停，平倉與停損也不會送。請先在 CTPro 關掉「交易進行中」，到{app}核對 {root} 部位。"
            f"核對完先打開它，再按「啟動下單」。")

def unbooked_words(venue, root, lots, en=False):
    """The HALT reason when a fill CTPro made could not be written into the book (the next read books it)."""
    if en:
        return (f"{root}: a {abs(lots):d}-lot fill by CTPro wasn't recorded. All trading paused. Check {root}, then press "
                f"Start Trading; Blave records it next round.")
    return (f"CTPro 成交的 {root} {abs(lots):d} 口記不進帳本。自動下單已全部暫停，平倉與停損也不會送。"
            f"核對 {root} 部位後按「啟動下單」，Blave 下一輪會再記一次。")


def over_reminder_words(venue, root, book, held, lo, hi, en=False, added=False, over=False):
    """The hourly P1 row while an unexplained reading stays after the user resumed (Wei 12-18). `over` / `added`: more of
    its own side than every target — the HALT's figure and steps (unexplained_words, UX audit F4): close the extra counted
    from the farthest target, no switch to turn off (F1). Anything else: the other mismatch — turn off 交易進行中, check,
    turn it back on."""
    name = {VENUES[0]: "群益", VENUES[1]: "統一", VENUES[2]: "永豐"}.get(venue, venue)
    if over or added:
        far = hi if held > 0 else lo
        n = abs(held - far)
        if en:
            en_name = {"群益": "Capital", "統一": "President", "永豐": "SinoPac"}.get(name, name)
            return (f"{en_name} {root} still holds {held:+d}, target {far:+d}. CTPro mode keeps no lots of your own. Close "
                    f"the extra {n} at the broker. Reminded hourly until it matches.")
        return (f"{name} {root} 帳上還是 {held:+d} 口，目標 {far:+d} 口。CTPro 模式不能留自己的口數，"
                f"請到券商平掉多的 {n} 口。對上之前每小時提醒一次。")
    if en:
        en_name = {"群益": "Capital", "統一": "President", "永豐": "SinoPac"}.get(name, name)
        return (f"{en_name} {root} still holds {held:+d}, book {book:+d}, CTPro asked {lo:+d} to {hi:+d}. Turn off "
                f"“交易進行中” (trading on) in CTPro, check {root}, then turn it back on. Reminded hourly until it matches.")
    told = f"{lo:+d}" if lo == hi else f"{lo:+d} 到 {hi:+d}"
    return (f"{name} {root} 帳上還是 {held:+d} 口，Blave 帳本 {book:+d} 口、寫給 CTPro 的是 {told} 口。"
            f"請先在 CTPro 關掉「交易進行中」，核對完 {root} 部位再打開。對上之前每小時提醒一次。")


MANUAL_STATES = ("lowered", "pending", "reentered", "reentry_held")


def manual_short_words(venue, root, book, held, state="lowered", target=None, en=False):
    """The P2 row when the account held less than the book with nothing in flight (most often closed by hand; code-auditor
    ctpro-b B1, R3-2) — no 補, no six checks. `state`: lowered (book and CTPro's file at the account), pending (the file
    could not come down yet — HALT, a held file — Blave retries every read), reentered (the strategy's target landed in
    the file after it: re-entering), reentry_held (that target was refused by a gate)."""
    name = {VENUES[0]: "群益", VENUES[1]: "統一", VENUES[2]: "永豐"}.get(venue, venue)
    tgt = f"{int(target):+d}" if isinstance(target, int) else "?"
    if en:
        en_name = {"群益": "Capital", "統一": "President", "永豐": "SinoPac"}.get(name, name)
        head = f"{en_name} {root} held {held:+d}, less than Blave's book {book:+d} (likely closed by hand). "
        return head + {
            "lowered": f"Book and CTPro's file set to {held:+d}.",
            "pending": f"Book set to {held:+d}. CTPro's file isn't lowered yet, and Blave lowers it as soon as it can.",
            "reentered": f"Book set to {held:+d}. Blave re-entered per the strategy, setting CTPro's target to {tgt}. To stop, press "
                         f"Pause Trading.",
            "reentry_held": f"Book and CTPro's file set to {held:+d}. The strategy's target of {tgt} is held back for now, and "
                            f"Blave writes it later.",
        }[state]
    head = f"{name} {root} 帳上 {held:+d} 口，比 Blave 帳本 {book:+d} 口少（多半是手動平掉的）。"
    return head + {
        "lowered": f"帳本與 CTPro 的口數檔已改成 {held:+d} 口。",
        "pending": f"帳本已改成 {held:+d} 口。CTPro 的口數檔還沒改，Blave 能改時會先改成 {held:+d} 口。",
        "reentered": f"帳本已改成 {held:+d} 口。Blave 已照策略重新進場，寫給 CTPro {tgt} 口。要停，請按「暫停下單」。",
        "reentry_held": f"帳本與 CTPro 的口數檔已改成 {held:+d} 口。策略要的 {tgt} 口暫時被擋，Blave 之後會再寫。",
    }[state]


# ── Roll windows (spec §5.4 rule 2) ────────────────────────────────────────────────────────────────────────
# CTPro keeps its rolls in DB\UserSettlementNew: one row per group and contract month, 換倉日期 + 換倉時間 (the
# user can set any time: ctpro-test's 12-18 roll ran 11:30), a row consumed once its roll ran. Each poll reads it
# (only when it changed) and keeps every roll time seen in Blave's record, so the window outlives the row. A
# window is ROLL_PRE_S before to ROLL_POST_S after the roll (12-18: notice 11:30:00.8, both legs out by 11:30:02.9,
# CTPro's own re-read 11:30:08). Never read: the default (settlement day's weekday before, 13:25) stands in.
USER_SETTLEMENT_PATH = CTPRO_HOME + r"\DB\UserSettlementNew"
PRODUCT_WAIT_S = 8   # 群益, CTPro v4.1.87: written within 1 s of 〔儲存設定〕; picked but not saved, that group's rows are gone until the save
ROLL_PRE_S = 120
ROLL_POST_S = 600
ROLL_KEEP_S = 3 * 86400
_ROLLS = "_rolls"
_BROKER_NAMES = {venue_traits.CAPITAL: "群益", venue_traits.PRESIDENT: "統一", venue_traits.SINOPAC: "永豐"}
# CTPro's own spellings: ctpro-test 12-18 shows 群益 only (劵商, GroupSignalNew's Broker) and DB files FFProduct_Capital /
# FFProduct_PFCF; 統一 / 永豐 rows are unmeasured — any of these in the field names that broker
_BROKER_ALIASES = {venue_traits.CAPITAL: ("群益", venue_traits.CAPITAL, "skcom"),
                   venue_traits.PRESIDENT: ("統一", venue_traits.PRESIDENT, "pfcf", "unitrade"),
                   venue_traits.SINOPAC: ("永豐", venue_traits.SINOPAC, "shioaji", "spf")}


def broker_of(name):
    """The venue a CTPro broker field names (spacing and case ignored, a longer name like 統一期貨 included); None for a
    name none of the three matches."""
    key = re.sub(r"\s+", "", str(name or "")).casefold()
    hits = [v for v, names in _BROKER_ALIASES.items() if any(n.casefold() in key for n in names)]
    return hits[0] if len(hits) == 1 else None


_CAPITAL_ROOT = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}


def _settlement_rows(raw):
    """UserSettlementNew's rows (one per group and contract month) as {field: text}; None when the bytes do not parse."""
    import xml.etree.ElementTree as ET
    text = _decode(raw, _codec(raw))
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    text = re.sub(r"^\ufeff?\s*<\?xml[^>]*\?>", "", text)
    try:
        tree = ET.fromstring(text)
    except ET.ParseError:
        return None
    return [{ch.tag.split("}")[-1]: (ch.text or "").strip() for ch in el if len(ch) == 0} for el in tree.iter()]


def _row_root(f):
    """The product of one row, by 商品代碼 / 交易代碼, never the group's name (the user names it); None: not TXF / MXF / TMF."""
    code, trade = (f.get("商品代碼") or "").upper(), (f.get("交易代碼") or "").upper()
    m = re.match(r"^(MTX|TX|TM)\d", trade)
    return code if code in ROOTS else trade[:3] if trade[:3] in ROOTS else _CAPITAL_ROOT[m.group(1)] if m else None


def products_missing(venue, roots):
    """Of `roots`, the products no group in CTPro trades: the gear's 商品代碼 starts at MXF whatever the file is called, so
    a Blave_TMF group left at it trades 5 times the size. Read from UserSettlementNew at CTPro's default path. [] unless
    every row can be told: no file, not parsed, no row of this broker, a broker or product this does not know (統一's and
    永豐's rows are unmeasured) — the setup's own list asks the user to look. A second group of the product hides a wrong one."""
    try:
        if os.path.getsize(USER_SETTLEMENT_PATH) > DB_MAX_BYTES:
            return []
        rows = _settlement_rows(read_retry(_read_bytes, USER_SETTLEMENT_PATH))
    except Exception:  # noqa: BLE001 — CTPro's own file: nothing about it may stop the setup
        return []
    rows = [f for f in rows or [] if "商品代碼" in f or "交易代碼" in f]
    brokers = [broker_of(f.get("劵商") or f.get("券商")) for f in rows]
    have = [_row_root(f) for f, b in zip(rows, brokers) if b == venue]
    if not have or None in have or None in brokers:
        return []
    return [r for r in roots if r not in have]


def _products_wait(venue, roots):
    """products_missing, read again for a few seconds while it names one."""
    until = time.monotonic() + PRODUCT_WAIT_S
    while True:
        gone = products_missing(venue, roots)
        if not gone or time.monotonic() >= until:
            return gone
        _sleep(1.0)


def settlement_rolls(raw, venue, unknown=None):
    """[(root, epoch)] of the rolls in UserSettlementNew's bytes for `venue`'s broker (broker_of; a row naming another
    broker, or a broker name broker_of does not know, is left out — the latter's names added to `unknown`); None when it
    does not parse."""
    from datetime import datetime
    from lib.president_contracts import TAIPEI
    rows = _settlement_rows(raw)
    if rows is None:
        return None
    out = []
    for f in rows:
        if "換倉日期" not in f or "換倉時間" not in f:
            continue
        broker = f.get("劵商") or f.get("券商") or ""
        if broker and broker_of(broker) != venue:
            if broker_of(broker) is None and unknown is not None:
                unknown.add(broker[:20])
            continue
        root = _row_root(f)
        hm = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", f["換倉時間"])
        day = re.match(r"(\d{4})-(\d{2})-(\d{2})", f["換倉日期"])
        if root is None or not hm or not day:
            continue
        try:
            at = datetime(int(day.group(1)), int(day.group(2)), int(day.group(3)), int(hm.group(1)),
                          int(hm.group(2)), tzinfo=TAIPEI).timestamp()
        except ValueError:
            continue
        out.append((root, at))
    return out


def note_rolls(venue, now=None):
    """Read UserSettlementNew (CTPro's default path, USER_SETTLEMENT_PATH) when it changed and keep its roll times in
    the record. Read only on CTPro's side; never raises."""
    now = _now() if now is None else now
    try:
        route = load_route()
        if not route or route.get("on") is not True or route.get("venue") != venue:
            return
        path = USER_SETTLEMENT_PATH
        st = os.stat(path)
        with _state_lock():
            state = _load_state()
            keep = state.get(_ROLLS) if isinstance(state.get(_ROLLS), dict) else {}
            seen = [st.st_mtime, st.st_size]
            got, unknown = None, set()
            if keep.get("seen") != seen and st.st_size <= DB_MAX_BYTES:
                got = settlement_rolls(read_retry(_read_bytes, path), venue, unknown)
                if unknown and "unknown" not in _ROLL_NOTED:
                    guard.audit("ctpro_roll_broker_unknown", venue=venue, names=sorted(unknown)[:5])
                if unknown:
                    _note_once("unknown", f"ctpro: CTPro's roll table names brokers Blave does not know: {sorted(unknown)}")
            times = {r: [float(t) for t in v if isinstance(t, (int, float)) and now - t < ROLL_KEEP_S]
                     for r, v in (keep.get("at") or {}).items() if r in ROOTS and isinstance(v, list)}
            for root, at in got or []:
                if now - at < ROLL_KEEP_S and at not in times.setdefault(root, []):
                    times[root].append(at)
            # "read" (the default window off) only once a row of this broker was there: a table whose broker field this
            # does not recognise keeps the default window (code-auditor ctpro-b B3)
            new = {"at": {r: sorted(v) for r, v in times.items() if v},
                   "seen": seen if got is not None else keep.get("seen"),
                   "read": True if got else bool(keep.get("read"))}
            if new != keep:
                state[_ROLLS] = new
                _save_state(state)
    except Exception as e:  # noqa: BLE001 — the default window stands in; never the poll's reason to fail
        _note_once("read", f"ctpro: CTPro's roll table not read ({type(e).__name__})")
        return
    _ROLL_NOTED.discard("read")


_ROLL_NOTED = set()


def _note_once(what, msg):
    """One warning per kind until it clears (note_rolls runs every 5 s: a CTPro elsewhere would log 17,000 a day)."""
    if what not in _ROLL_NOTED:
        _ROLL_NOTED.add(what)
        logging.warning(msg)


def _default_roll(root, t):
    """CTPro's default roll (spec §5.4: settlement day's business day before, 13:25 Taipei) nearest `t`: the
    weekday before the third Wednesday (TAIFEX holidays are not known here — the time-independent count covers it)."""
    from datetime import datetime, timedelta
    from lib import president_contracts as tw
    d = datetime.fromtimestamp(t, tw.TAIPEI)
    out = []
    for dy, dm in ((d.year, d.month), (d.year + (d.month == 12), d.month % 12 + 1)):
        settle = tw.settlement_at(dy, dm).astimezone(tw.TAIPEI)
        prev = settle - timedelta(days=1)
        out.append(prev.replace(hour=13, minute=25, second=0, microsecond=0).timestamp())
    return out


def rolling(root, t):
    """`t` (an account read's start) is inside a roll window of `root`: one CTPro's table gave (kept in the record),
    or the default one while the table was never read."""
    keep = _load_state().get(_ROLLS)
    keep = keep if isinstance(keep, dict) else {}
    times = [x for x in ((keep.get("at") or {}).get(root) or []) if isinstance(x, (int, float))]
    if not keep.get("read"):
        times += _default_roll(root, t)
    return any(at - ROLL_PRE_S <= t <= at + ROLL_POST_S for at in times)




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


def wait_flat(read, roots, grace_s=None, poll_s=5.0, refresh=None, stop=None):
    """Poll read() (read_account: the positions and when that read began) until every root in `roots` reads 0 lots, at
    most grace_s (GRACE_S; one read only while the market is shut — nothing fills then). Returns
    the roots still open ({root: lots}, or None: not known — the read failed, or none began after the root's file was
    last written, nor after the market shut). stop(): checked before each read — true ends the wait at once with what is known (close_symbol's
    paused close: HALT lifted)."""
    grace = 0 if market_shut() else (GRACE_S if grace_s is None else grace_s)
    deadline = time.monotonic() + grace
    # no record of the write: from now on, a read already there proves nothing
    since = {r: time.time() if at is None else at for r, at in ((r, written_at(r)) for r in roots)}
    ask = _asker(refresh)
    left = {r: None for r in roots}
    while True:
        if stop and stop():
            return left
        began = None
        try:
            rows, began = read()
            left = {r: account_net(rows, r) if judges(began, since[r]) else None for r in roots}   # raises on a
            left = {r: n for r, n in left.items() if n != 0}                      # code it cannot place: not flat
        except Exception as e:
            logging.warning(f"ctpro: account read while waiting for the close failed ({type(e).__name__})")
        if not left or time.monotonic() >= deadline:
            return left
        ask(began)
        _sleep(poll_s)


def close_row(root, still, source):
    """(message, extra) for a product written 0 and not flat yet: CTPro switched its strategy off
    (check_disabled's record) — it will not send at all; after hours it waits for the open; in session it
    is CTPro not following. Every row gives the two ways out."""
    held = "帳上讀不到" if still is None else f"帳上還有 {still:+d} 口"
    watch = _load_state().get(_WATCH)
    off = (watch.get("off") if isinstance(watch, dict) else None) or {}
    name = signal_name(root)
    if isinstance(off, dict) and name in off:
        # CTPro switched the strategy off (check_disabled): the six checks would all look fine on its screen
        note = (off.get(name) or {}).get("note") if isinstance(off.get(name), dict) else ""
        msg = f"{source}: 已請 CTPro 把 {root} 平掉，{held}。" + DISABLED_CLOSE_WORDS.format(
            name=name, why=f"（{note}）" if note else "")
        reason = "ctpro_disabled"
    elif market_shut():
        msg = (f"{source}: 已請 CTPro 把 {root} 平掉，{held}。現在收盤，CTPro 開盤後才會送；"
               f"開盤後按「重新檢查」。要現在處理，先在 CTPro 關掉「交易進行中」，再按「改由 Blave 直接平」。")
        reason = "ctpro_queued"
    else:
        msg = (f"{source}: 已請 CTPro 把 {root} 平掉，{held}。請到 CTPro 確認{CHECK_WORDS}。"
               f"處理後按「重新檢查」，或先在 CTPro 關掉「交易進行中」，再按「改由 Blave 直接平」。")
        reason = "ctpro_lag"
    # held_known false: the account could not be read — "still there" is not known (review-e3 必改 3)
    return msg, {"kind": "manual_close_required", "symbols": root, "reason": reason,
                 "exits": ["recheck", "direct"], **({"held_known": False} if still is None else {})}


def portfolio_roots(venue):
    """The products a strategy routed to `venue` trades, in ROOTS order."""
    from lib import portfolio
    cfg = portfolio.load_portfolio_config()
    out = set()
    for name in portfolio.strategy_amounts(cfg):
        if venue not in {str(v).lower() for v in portfolio.strategy_venues(name, cfg)}:
            continue
        try:
            root = portfolio.txf_root(portfolio._strategy_key(name))
        except Exception:
            root = None
        if root in ROOTS:
            out.add(root)
    return [r for r in ROOTS if r in out]


def _current_account(venue, acct, env, op, leaving=(), until=None, after=None):
    """The account for a lots check, from a read late enough for `op`: check — one that began after the check did (a lot
    the user traded since the last read); verify — after the setup wrote the files; back — SETTLE_S after the last write
    CTPro acts on, GRACE_S (when 沒跟上 starts) for a product in `leaving`: its exit is not in the account yet; with
    `after`, one that began after that too. Asks the worker and waits up to FRESH_WAIT_S, not past `until` (monotonic);
    then NoFreshRead."""
    start = time.time()
    if op == "back":
        ats = [at if at is None or r not in leaving else at + GRACE_S - SETTLE_S
               for r, at in ((r, written_at(r, setup=False)) for r in ROOTS)] + [None if after is None else after - SETTLE_S]
    else:
        ats = [start if op == "check" else written_at(r) for r in ROOTS]
        ats = [None if at is None else at - SETTLE_S for at in ats]   # no order of CTPro's to settle
    since = max((at for at in ats if at is not None), default=None)
    ask, deadline = _asker(lambda: request_refresh(venue, close=True)), time.monotonic() + FRESH_WAIT_S
    deadline = deadline if until is None else min(deadline, until)
    while True:
        rows, began = read_account(acct, env)
        if judges(began, since):
            return rows
        if time.monotonic() >= deadline:
            raise NoFreshRead(f"ctpro: no {venue} account read began after the lot files were written")
        if since is None or time.time() >= since:   # an earlier one would be too early to judge
            ask(began)
        _sleep(2.0)


def lots_check(venue, op="back", until=None, after=None):
    """The setup's 核對口數 (spec §4 step 3) and 改回's: per product the portfolio trades or anything holds, Blave's book
    and the account (every contract month). Returns [{root, book, held}]; raises when the account or the book
    cannot be read, or the account was not read late enough (_current_account) — a failed read never passes."""
    import importlib
    from lib import portfolio
    from lib.venue_wiring import read_env
    if venue not in VENUES:
        raise ValueError(f"ctpro: {venue} is not a TW broker CTPro sends for")
    from lib import accounts
    if portfolio._book_key(venue) != accounts.owner_of(venue, strict=True):   # run without BLAVE_ACCOUNT, by hand
        raise OSError(f"ctpro: this process reads another book than {venue}'s account's")
    if portfolio.ledger_positions(venue) is None:
        raise RuntimeError("ctpro: Blave's own book (self_ledger) is needed to size CTPro's targets")
    ledger = portfolio.ledger_positions(venue) or {}
    try:
        leaving = _asks({r: book_net(ledger.get(r)) for r in ROOTS}, "reduce") if op == "back" else ()
    except WriteFailed:
        leaving = ()   # no route folder: nothing asks CTPro for anything (_setup_cli's own look refuses)
    except (OSError, ValueError) as e:
        raise RuntimeError(f"ctpro: Blave's record of the lot files cannot be read ({type(e).__name__})") from None
    rows = _current_account(venue, importlib.import_module(f"lib.account_{portfolio.venue_of(venue)}"),
                            read_env(os.path.join(_WS, ".env")), op, leaving, until, after)
    ledger = portfolio.ledger_positions(venue) or {}   # after the wait: a fill booked meanwhile is in it
    roots = set(portfolio_roots(venue))
    out = []
    for root in ROOTS:
        book, held = book_net(ledger.get(root)), account_net(rows, root)
        if root in roots or book or held:
            out.append({"root": root, "book": book, "held": held})
    return out


class SetupStuck(OSError):
    """A Blave_*.txt in the setup folder that is not Blave's could not be moved aside (held open)."""

    def __init__(self, name):
        super().__init__(f"ctpro: {name} could not be moved aside")
        self.name = name


def write_initial(venue, rows):
    """Each product's file at the book (= the account: lots_check passed), recorded like every write so the
    tamper check knows it. Only while the route names this venue and folder and is not on yet; no target moves
    (base = target), so no gate has an intent to refuse — HALT included (spec §4 step 4). A Blave_*.txt there that
    is not what Blave last wrote is moved aside first (kept, audited ctpro_tamper) without a HALT: the route is off
    and the file written in its place says what the account holds, so CTPro reading it sends nothing (T4) — this
    write is the way out of a setup folder someone else wrote to. Returns (the names written, the file names set
    aside) — the second goes to the setup box, the user's only sign someone else wrote there."""
    if not B_READY:
        raise RuntimeError("ctpro: writing CTPro targets is off until the book side ships (B_READY) — "
                           "nothing written")
    route = load_route()
    if not route or route.get("venue") != venue or route.get("on") is True:
        raise RuntimeError(f"ctpro: the setup writes only while {venue}'s route is set and not on yet")
    folder = _folder(route)
    names = []
    for r in rows:
        if r["book"] != r["held"]:
            raise ValueError(f"ctpro: {r['root']} book {r['book']} ≠ account {r['held']} — nothing written")
    known = {signal_name(x).lower() + ".txt" for x in ROOTS}
    moved = []

    def aside(name):
        # only a file that really moved is reported moved: one still there (CTPro has it open) stops the setup —
        # an unknown Blave_*.txt left in the folder may be read by CTPro as another strategy (code-auditor R5)
        if _quarantine(venue, folder, name).get("state") != "moved":
            raise SetupStuck(name)
        moved.append(name)
    for name in os.listdir(folder):
        if name.lower().startswith("blave_") and name.lower().endswith(".txt") and name.lower() not in known:
            aside(name)
    mine = {r["root"] for r in rows}
    for root in ROOTS:   # a product the portfolio does not trade: a file there that is not Blave's goes aside too
        if root not in mine:
            with _root_lock(root):
                if _tampered(_load_state().get(root), _current(root, folder), folder):
                    aside(signal_name(root) + ".txt")
                    _put(root, {})
    for r in rows:
        with _root_lock(r["root"]):
            row, current = _load_state().get(r["root"]), _current(r["root"], folder)
            # not Blave's, or Blave's from an earlier setup at another target (the book moved since 改回): set aside and
            # written fresh — the setup's file is the account, never a move the gates would have to judge
            if _tampered(row, current, folder) or file_target(current) not in (None, int(r["book"])):
                aside(signal_name(r["root"]) + ".txt")
                _put(r["root"], {})
            _write_locked(venue, r["root"], int(r["book"]), int(r["book"]), SETUP, None, folder)
        names.append(signal_name(r["root"]))
    return names, moved


def _asks(book, intent):
    """The products whose file (what CTPro sees, or what Blave last wrote) still asks CTPro for a move of `intent` from
    `book` ({root: lots}): "entry" — lots past the book, "reduce" — an exit only (a flip counts as an entry)."""
    folder = _folder(load_route())
    state = _load_state(strict=True)
    out = []
    for root in ROOTS:
        row = state.get(root)
        told = [row.get("target") if _recorded(row, folder) else None]
        try:
            told.append(file_target(_current(root, folder)))
        except OSError:
            pass   # held open now: what Blave last wrote stands (a changed file is check_tamper's to stop)
        moves = {m for t in told if isinstance(t, int) for m in legs(book.get(root, 0), t)}
        if intent in moves and (intent == "entry" or "entry" not in moves):
            out.append(root)
    return out


def _files_to_book(venue, roots, book):
    """改回 with an entry CTPro has not made: each file back at the book, so CTPro does not fill it after Blave took the
    sending back. Only right after a read showed the account at the book (_setup_cli) — a lot CTPro had filled meanwhile
    would be sold by this write."""
    if not B_READY:
        raise RuntimeError("ctpro: writing CTPro targets is off (B_READY) — nothing written")
    if not routed(venue):
        raise RuntimeError(f"ctpro: {venue} is not routed to CTPro — nothing written")
    if not polls_here(venue):   # as write_target: this process is another account of the broker
        raise RoutedToCTPro(venue, roots[0])
    folder = _folder(load_route())
    for root in roots:
        with _root_lock(root):
            res = _write_locked(venue, root, book.get(root, 0), book.get(root, 0), TAKE_BACK, None, folder)
        if res.get("deferred"):
            raise _Deferred(f"{root}: CTPro would count one change too many before {res['due']:.0f}")


def _take_back_wait(roots, book):
    """Seconds until CTPro may see each of these files change once more (churn_due: it switches a product off for good)."""
    folder, state, now = _folder(load_route()), _load_state(), _now()
    dues = [churn_due(_hist(state.get(r)), file_target(_current(r, folder)) or 0, book.get(r, 0), now) for r in roots]
    return max([d - now for d in dues if d is not None], default=0.0)


def handed_back_at(venue):
    """When the user switched `venue` back from CTPro to Blave Direct (the runtime's off_at), None: never, or the clock was
    set back since. An unreadable route refuses every order anyway (routed)."""
    try:
        at = ((load_route() or {}).get("off_at") or {}).get(venue_traits.venue_of(venue))
    except (OSError, ValueError, AttributeError):
        return None
    return float(at) if isinstance(at, (int, float)) and at <= time.time() else None


def settled_since_back(venue, began):
    """A read that began at `began` may size a direct close: CTPro's last order may have filled right up to the switch, and
    a close on an older read would be a second one — 群益's opens the other way."""
    return judges(began, handed_back_at(venue))


def wait_since_back(venue, acct, env):
    """manager/close_symbol before a direct close: waits up to FRESH_WAIT_S for that read, then NoFreshRead."""
    ask, deadline = _asker(lambda: request_refresh(venue, close=True)), time.monotonic() + FRESH_WAIT_S
    while handed_back_at(venue) is not None:
        began = read_account(acct, env)[1]
        if settled_since_back(venue, began):
            return
        if time.monotonic() >= deadline:
            raise NoFreshRead(f"ctpro: no {venue} account read began after the switch back to Blave Direct")
        ask(began)
        _sleep(2.0)


def files_at_book(rows):
    """Every product's file says its book, and Blave's record says Blave wrote it (the hand-over's last check)."""
    route = load_route()
    folder = _folder(route)
    state = _load_state()
    for r in rows:
        row = state.get(r["root"])
        content = _current(r["root"], folder)
        if not _recorded(row, folder) or row.get("content") != content or file_target(content) != r["book"]:
            return False
    return True


def _setup_paused(venue):
    """state/HALT or the broker account's own, or no sign of that account's reconciler (its heartbeat and progress
    stamp both older than 300 s, or older than a stop mark, the machine's or the account's). On a machine with several
    accounts the account is the one that owns `venue` (guard.hand_wired_owner), else the machine's. Weaker than the runtime's own
    gate (ctpro_local._halted asks the daemon's supervisor, which knows a process just spawned): this one only reads
    files, so a reconciler that started and has not beaten yet passes. It guards the agent running `check` itself,
    which writes only the account's own lots with the route off."""
    owner = guard.hand_wired_owner(venue_traits.venue_of(venue))
    if guard.halted() or guard.account_halted(owner):
        return True

    def path(rel):
        return os.path.join(_WS, guard.p(rel, owner))
    beats = []
    for name in ("reconciler", "reconciler_progress"):   # = runtime reconciler_presence.last_sign_of_life
        try:
            beats.append(os.path.getmtime(path(f"state/heartbeat/{name}")))
        except OSError:
            pass
    if not beats:
        return True
    beat = max(beats)
    if time.time() - beat > 300:
        return True
    marks = []
    for rel in {"state/reconciler_stop_mark", guard.p("state/reconciler_stop_mark", owner)}:   # the runtime writes the first
        try:
            marks.append(os.path.getmtime(os.path.join(_WS, rel)))
        except OSError:
            pass
    return bool(marks) and max(marks) >= beat


def other_accounts(venue):
    """Another exchange account of `venue`'s broker on this machine (lib/accounts: .env), or this process running for
    one: CTPro logs in to one broker account, so the route is not set up beside a second (Wei 12-18). The broker's own
    account may be an added one (`capital__a2`: accounts.owner_of). Unreadable: True."""
    try:
        from lib import accounts
        owner = accounts.owner_of(venue, strict=True)
        if accounts.current() not in (None, owner):
            return True
        ids = accounts.env_accounts(accounts.parse_env(os.path.join(_WS, ".env")))
        return any(a != owner for a in ids if venue_traits.venue_of(a) == venue)
    except Exception:  # noqa: BLE001 — not knowing is no pass
        return True


def _setup_cli(argv):
    """python -m lib.ctpro_route check|verify|back <venue> [ctpro-off] — the runtime's ctpro_local runs it (spec §4).
    One JSON line: code OK / MISMATCH / NOT_WRITTEN / READ_FAILED / NO_BOOK / FAILED / NOT_OPEN / CONFIRM_OFF / PRODUCT, the rows, the files.
    PRODUCT: verify, `prods` = the products no group in CTPro is set to (products_missing).
    READ_FAILED: also when no read late enough came (NoFreshRead). back: any lot held is CONFIRM_OFF until the user says
    CTPro is off (`ctpro-off`) — left on, it can buy back what Blave closes, or closes the same lot twice (`exits`: the
    products whose exit it has not made). An entry it has not made is taken back (_files_to_book), the account read once more."""
    op, venue, said = (argv + ["", "", ""])[:3]
    until = time.monotonic() + BACK_WAIT_S if op == "back" else None

    def unsaid(rows):   # looked at after every read: CTPro may fill, and the reconciler book, while this waits
        book = {r["root"]: r["book"] for r in rows}
        return ({"rows": rows, "code": "CONFIRM_OFF", "exits": _asks(book, "reduce")}
                if any(book.values()) and said != "ctpro-off" else None)
    if op in ("check", "verify") and venue_traits.venue_of(venue) not in OPEN:
        return {"code": "NOT_OPEN", "error": f"CTPro is not open for {venue} yet — Blave Direct sends its orders"}
    if op == "check" and not _setup_paused(venue):
        return {"code": "NOT_HALTED"}   # the agent can run this too: the runtime's own gate, again here
    if op in ("check", "verify") and other_accounts(venue):
        return {"code": "MULTI_ACCOUNT"}   # a second account of this broker here: CTPro would trade one of them
    try:
        rows = lots_check(venue, op=op, until=until)
        book = {r["root"]: r["book"] for r in rows}
        level = op == "back" and all(r["book"] == r["held"] for r in rows)
        if level and unsaid(rows):
            return unsaid(rows)
        entries = _asks(book, "entry") if level else []
        if entries:
            if not _setup_paused(venue):
                return {"code": "NOT_HALTED"}   # the agent can run this too, and this one writes
            try:
                wait = _take_back_wait(entries, book)
                if time.monotonic() + wait > until:
                    raise _Deferred(f"CTPro may not see another change for {wait:.0f} s")
                _sleep(wait)
                # again, begun after this: what CTPro filled since the last read is not to be sold
                rows = lots_check(venue, op=op, until=until, after=time.time())
                if any(r["book"] != r["held"] for r in rows):
                    return {"rows": rows, "code": "MISMATCH"}
                if unsaid(rows):
                    return unsaid(rows)
                _files_to_book(venue, entries, {r["root"]: r["book"] for r in rows})
            except NoFreshRead:
                raise
            except Exception as e:   # held open, or changed by someone else (guard.Halted): not taken back
                return {"rows": rows, "code": "FAILED", "error": f"{type(e).__name__}: {str(e)[:200]}"}
            rows = lots_check(venue, op=op, until=until)
    except NoFreshRead as e:
        return {"code": "READ_FAILED", "error": str(e)[:200]}
    except RuntimeError as e:
        return {"code": "NO_BOOK" if "self_ledger" in str(e) else "FAILED", "error": str(e)[:200]}
    except Exception as e:
        return {"code": "READ_FAILED", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    out = {"rows": rows}
    if any(r["book"] != r["held"] for r in rows):
        return {**out, "code": "MISMATCH"}
    if op == "check":
        try:
            out["files"], out["moved"] = write_initial(venue, rows)
        except SetupStuck as e:
            return {**out, "code": "FILE_STUCK", "stuck": [e.name]}
        except Exception as e:
            return {**out, "code": "FAILED", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    elif op == "verify" and not files_at_book(rows):
        return {**out, "code": "NOT_WRITTEN"}
    elif op == "verify":
        try:
            gone = _products_wait(venue_traits.venue_of(venue), [r["root"] for r in rows])
        except Exception:  # noqa: BLE001 — CTPro's own file: nothing about it may stop the setup
            gone = []
        if gone:
            return {**out, "code": "PRODUCT", "prods": gone}
    elif op == "back":
        book = {r["root"]: r["book"] for r in rows}
        try:
            if _asks(book, "entry"):
                return {**out, "code": "FAILED", "error": "the lot file moved again"}
            if unsaid(rows):
                return unsaid(rows)
        except Exception as e:
            return {**out, "code": "FAILED", "error": f"{type(e).__name__}: {str(e)[:200]}"}
    else:
        return {"code": "FAILED", "error": "unknown op"}
    return {**out, "code": "OK"}


if __name__ == "__main__":
    import sys
    print(json.dumps(_setup_cli(sys.argv[1:]), ensure_ascii=False))
