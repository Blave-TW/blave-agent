"""Orders the venue took (or may have) whose outcome is not known — parked until it is.

Under self_ledger a fill that was never confirmed is missing from the book, so the
next round would send the same order again and double the position. An order lib
that cannot confirm an order it sent raises a subclass of OrderOutcomeUnknown
carrying the venue's order id and/or our client order id; lib/portfolio parks it
here. While parked, its symbol gets no entry legs; reduce-only closes of what the
book holds still go out (stops keep working). Each round the order is queried
first: a fill is booked from the venue's numbers, a terminal no-fill releases it,
anything else keeps it parked — never a HALT. A reminder after REMIND_AFTER_S,
then at REMIND_AGAIN_S and every REMIND_EVERY_S (counted from the park).
resolve() is the agent's way out after the user read the position on the venue. An unknown outcome that cannot be parked (no ids, or
this file cannot be written) is a HALT instead (lib/portfolio.park_or_halt).
canon notifications.md §3 `order_unconfirmed`.

Stdlib only, no lib/portfolio import at module level (portfolio imports this).
"""
import importlib
import json
import logging
import math
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None
try:
    from lib.winreplace import atomic_replace, load_json, read_retry
except ImportError:  # half-updated workspace
    atomic_replace = os.replace

    def read_retry(read, *args):
        return read(*args)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

try:
    from lib.accounts import p
except ImportError:  # half-updated workspace (lib/accounts.py not landed): lib.guard's copy of the rule
    from lib.guard import p

PATH = p("state/order_unconfirmed.json")
LOCK_PATH = p("state/order_unconfirmed.lock")
REMIND_AFTER_S = 3600
REMIND_AGAIN_S = (86400, 3 * 86400)
REMIND_EVERY_S = 7 * 86400
# how long a reconciler / agent call waits for the park lock (a 全部平倉 holds it for its whole
# run) before treating the file as unreadable for that call — never a hung round
LOCK_TIMEOUT_S = 5


class OrderOutcomeUnknown(Exception):
    """Base of every order lib's OrderNotConfirmed: the venue accepted the order (or
    may have) and its outcome is not known. The order MAY HAVE FILLED — query it,
    never resubmit blindly. venue / venue_symbol and order_id or client_order_id are
    what the reconciler needs to query it later; without them it cannot be parked."""

    def __init__(self, msg, venue=None, venue_symbol=None, order_id=None, client_order_id=None):
        super().__init__(msg)
        self.venue = venue
        self.venue_symbol = venue_symbol
        self.order_id = order_id
        self.client_order_id = client_order_id

    def parkable(self):
        return bool(self.venue and self.venue_symbol and (self.order_id or self.client_order_id))


def as_outcome_unknown(error, venue, venue_symbol, client_order_id):
    """An order lib's OrderNotConfirmed that predates the base class (a plain Exception): the
    same order outcome unknown, rebuilt as an OrderOutcomeUnknown carrying the caller's own ids.
    Only that class name, and only from the order call itself — it is raised after the POST
    by construction. A raw requests / JSON error is not wrapped: the lib reads rules, positions
    and prices before sending, and from outside a timeout there cannot be told from one after.
    None = not that case."""
    if isinstance(error, OrderOutcomeUnknown) or type(error).__name__ != "OrderNotConfirmed":
        return None
    return OrderOutcomeUnknown(str(error), venue=venue, venue_symbol=venue_symbol,
                               order_id=getattr(error, "order_id", None),
                               client_order_id=client_order_id)


class ParkUnreadable(RuntimeError):
    """The park file exists but cannot be read (or its lock is held past LOCK_TIMEOUT_S):
    which orders are parked is unknown, so nothing is sent this round (fail-closed)."""


class ParkBusy(ParkUnreadable):
    """Another process holds the lock past LOCK_TIMEOUT_S — a running 全部平倉 does, all the way through (hold)."""


def park_id(entry_or_err):
    """One id per parked order: the venue's order id, else ours."""
    g = entry_or_err.get if isinstance(entry_or_err, dict) else lambda k: getattr(entry_or_err, k, None)
    return str(g("order_id")) if g("order_id") else f"cid:{g('client_order_id')}"


_rlock = threading.RLock()
_held = {"depth": 0, "fh": None}


def _take(fh, timeout):
    """Non-blocking attempts until timeout (None = wait for it). Raises ParkUnreadable."""
    deadline = None if timeout is None else time.time() + timeout
    while True:
        try:
            if fcntl is not None:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if deadline is not None and time.time() >= deadline:
                raise ParkBusy(f"{LOCK_PATH} held by another process past {timeout}s")
            time.sleep(0.1)


@contextmanager
def _locked(timeout=LOCK_TIMEOUT_S):
    """The park file's lock — across processes (flock / msvcrt), re-entrant inside one
    (hold() wraps a whole 全部平倉 and the parks it makes inside take it again)."""
    if not _rlock.acquire(timeout=-1 if timeout is None else timeout):
        raise ParkUnreadable(f"{LOCK_PATH} busy in this process past {timeout}s")
    try:
        if _held["depth"] == 0:
            os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
            fh = open(LOCK_PATH, "a+")
            try:
                _take(fh, timeout)
            except Exception:
                fh.close()
                raise
            _held["fh"] = fh
        _held["depth"] += 1
        try:
            yield
        finally:
            _held["depth"] -= 1
            if _held["depth"] == 0:
                _held["fh"].close()
                _held["fh"] = None
    finally:
        _rlock.release()


def hold():
    """Keep every other process from settling a park meanwhile (manager/flatten: a fill
    booked after its ledger zeroing would be left open and unreported). Waits for the lock."""
    return _locked(timeout=None)


def read_held():
    """load() for a caller already inside hold()."""
    with _locked():
        return _read()


def _read():
    try:
        rows = load_json(PATH)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        # never set aside: this file is the only record of a possibly-filled order
        raise ParkUnreadable(f"{PATH} unreadable ({type(e).__name__})") from e
    if not isinstance(rows, dict):
        raise ParkUnreadable(f"{PATH} is not an object")
    return rows


def _write(rows):
    from lib import guard
    if hasattr(guard, "refuse_in_preview"):   # an older guard kept by an update has none
        guard.refuse_in_preview("a parked order")   # a signal_preview run changes no record of the bot's
    if not rows:
        try:
            read_retry(os.remove, PATH)   # Windows: another process reading it refuses this for a moment
        except FileNotFoundError:
            pass
        return
    tmp = f"{PATH}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(rows, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    atomic_replace(tmp, PATH)


def load():
    """{park_id: entry} (entry['key'] = the book key); {} when none. Raises ParkUnreadable."""
    with _locked():
        return _read()


def held_keys(rows):
    return {e.get("key") for e in (rows or {}).values() if isinstance(e, dict) and e.get("key")}


def park(key, err, signed_diff, reduce_only, asset_spec=None, contributors=None, now=None,
         netted_room=0.0, netted_exit=False, manual=False, venue=None, sign=None, limit=False,
         book_cap=None, book_cap_cost=None, sending=False):
    """Raises OSError when the file cannot be written — the caller HALTs then. manual=True: an
    order Blave cannot look up (no ids, or a venue / order type without a lookup): parked all the
    same so its symbol stays held after 啟動下單 and resolve() can book it, but never queried.
    limit=True: an order that may still rest — cancelled each round it reads unfinished — or any order
    sent on the spot side (its key is @spot: queried and cancelled there).
    book_cap: the most of its fill the book may take (a close of a whole account position);
    book_cap_cost the same in book cost, for a book row with no quantity (converted at the fill).
    sending: written just before the order leaves (manager/flatten) and dropped once its answer is in the book —
    one still there belongs to a process that died in between."""
    pid = (f"manual:{key}:{int((time.time() if now is None else now) * 1000)}" if manual
           else park_id(err))
    with _locked():
        rows = _read()
        rows[pid] = {
            "key": key, "venue": err.venue or venue, "venue_symbol": err.venue_symbol,
            # the order's direction on its own: signed_diff is 0 when it was sized without a
            # price (flatten at mark 0), and -0.0 would book a sell as a buy
            "sign": sign if sign in (1, -1) else (1 if float(signed_diff or 0) >= 0 else -1),
            "order_id": str(err.order_id) if err.order_id else None,
            "client_order_id": err.client_order_id or None,
            "signed_diff": signed_diff, "reduce_only": bool(reduce_only),
            "asset_spec": asset_spec, "contributors": contributors or [],
            "netted_room": float(netted_room or 0), "netted_exit": bool(netted_exit),
            "parked_at": time.time() if now is None else now,
            "at": datetime.utcnow().isoformat(), "reads": 0, "reminded_at": None,
            "error": str(err)[:200], "manual": bool(manual),
            **({"limit": True} if limit else {}),
            **({"sending": True} if sending else {}),
            **({"book_cap": float(book_cap)} if book_cap is not None else {}),
            **({"book_cap_cost": float(book_cap_cost)} if book_cap_cost is not None else {}),
            **({"ask": dict(err.ask)} if getattr(err, "ask", None) else {}),
        }
        _write(rows)
    return pid


def update(pid, **fields):
    """Set fields on a parked entry — only if it is still there (resolve() in another
    process may have released it meanwhile). False = gone."""
    with _locked():
        rows = _read()
        row = rows.get(pid)
        if not row:
            return False
        row.update(fields)
        _write(rows)
        return True


def release(pid):
    """Drop a parked entry. False = it was not there (someone else settled it)."""
    with _locked():
        rows = _read()
        if pid not in rows:
            return False
        del rows[pid]
        _write(rows)
        return True


def release_sending(pid):
    """Drop the entry only while it still is the mark written before the send: a park of the order's unknown outcome
    can carry the same id."""
    with _locked():
        rows = _read()
        if (rows.get(pid) or {}).get("sending"):
            del rows[pid]
            _write(rows)


def settle(pid, book):
    """Book a parked order's outcome, then release it — both under the park lock, so the
    reconciler and resolve() never both book it. book() runs only while the entry is
    still parked; a crash after it but before the release re-runs it next round, which
    is why lib/portfolio.book_unconfirmed skips a park id the book already has. False =
    it was already settled."""
    with _locked():
        rows = _read()
        if pid not in rows:
            return False
        book(rows[pid])
        del rows[pid]
        _write(rows)
        return True


def remind_due(entry, now):
    """True when the parked order is owed a reminder: first after REMIND_AFTER_S, then one for each
    REMIND_AGAIN_S / REMIND_EVERY_S mark passed since the last (several missed while stopped = one)."""
    at = float(entry.get("parked_at") or now)
    last = _reminded_at(entry, at)
    if last is None:
        return now - at >= REMIND_AFTER_S
    return _marks(now - at) > _marks(float(last) - at)


def repeat_days(entry, now):
    """Whole days parked when this reminder repeats one already sent, None for the first."""
    at = float(entry.get("parked_at") or now)
    return None if _reminded_at(entry, at) is None else int((now - at) // 86400)


def _reminded_at(entry, at):
    last = entry.get("reminded_at")
    if last is None and entry.get("reminded") is True:  # a park written before reminded_at
        return at + REMIND_AFTER_S
    return last


def _marks(age):
    age = max(age, 0)
    return sum(age >= s for s in REMIND_AGAIN_S) + int(age // REMIND_EVERY_S)


def outcome(order, terminal):
    """A venue lib's normalized get_order() dict → (executed_qty, avg_price) once the
    order is terminal (qty 0 = ended without a fill), None while not known."""
    if not isinstance(order, dict) or order.get("status") not in terminal:
        return None
    qty = float(order.get("executed_qty") or 0)
    price = float(order.get("avg_price") or 0)
    if not (math.isfinite(qty) and math.isfinite(price)):
        return None  # a number that is not one says nothing about what filled
    if qty > 0 and price <= 0:
        return None  # a fill without its price cannot be booked
    return qty, price


# the client order id a stop of Blave's is parked under (stop_unknown of the order lib) starts with → that lib
STOP_LIBS = {"cwstop.": "coinw", "kcstop.": "kucoin"}   # the venue whose order lib keeps it


def stop_lib(client_order_id):
    """The venue whose stop is parked under that id, None = it is no stop's."""
    return next((venue for head, venue in STOP_LIBS.items() if str(client_order_id or "").startswith(head)), None)


def _is_stop(entry):
    return stop_lib(entry.get("client_order_id")) is not None


def _stop_answered(entry, qty):
    """True = the parked "order" is a stop of Blave's (STOP_LIBS): that lib keeps what it closed, not the book."""
    if not _is_stop(entry):
        return False
    from lib.accounts import venue_of
    return importlib.import_module(f"lib.order_{venue_of(stop_lib(entry['client_order_id']))}").stop_answered(entry["client_order_id"], qty)


def _refuse_while_it_rests(entry, qty):
    """ValueError while CoinW still lists the parked entry, or one just like it, or its lists cannot be read: less than all of it filled is
    not its end then, and the next round would enter beside it. Other venues' parked limit orders are found by our id and taken off."""
    if str(entry.get("venue") or "").split("__")[0] != "coinw" or not entry.get("limit") or qty >= float(entry.get("book_cap") or math.inf) * (1 - 1e-9):
        return
    from lib import order_coinw
    from lib.venue_wiring import read_env
    try:
        left = order_coinw.still_rests(read_env(), entry["venue_symbol"], entry.get("order_id"), entry.get("client_order_id"))
    except Exception as e:
        raise ValueError(f"not released: CoinW's open orders cannot be read now ({type(e).__name__}: {str(e)[:120]}). Call this again in a minute") from e
    if left:
        raise ValueError(f"not released: CoinW still lists an unfilled {left['side']} order of {left['contracts']} contracts at {left['price']} "
                         f"(id {left['order_id']}) that may be this one. Ask the user to cancel it in the CoinW app. None of it filled: it is then "
                         f"let go by itself in about half a minute, no answer needed; some of it filled: call this again with how much")


def resolve(symbol, filled_qty, avg_price=None, park_id=None):
    """The user checked the venue: book what filled (base units, the venue's average
    fill price — required when anything filled, not for a stop's, STOP_LIBS) and release the symbol's parked
    order. 0 = nothing filled. Returns the released entry. For the agent, after the
    user has said how much filled; never guess the numbers. One parked order per
    call: park_id when given (a symbol can have two — an entry and a close), else the
    oldest on that symbol; the returned entry says which one it was."""
    filled_qty = abs(float(filled_qty))
    if not math.isfinite(filled_qty) or (avg_price is not None and not math.isfinite(float(avg_price))):
        raise ValueError("filled_qty and avg_price must be numbers — read them off the venue again")
    from lib.portfolio import book_unconfirmed, market_key, split_key

    def canon(k):
        sym, market = split_key(str(k))
        return market_key(sym.replace("-", "").upper(), market)

    rows = load()
    want = canon(symbol)
    hits = sorted(((e.get("parked_at") or 0, pid) for pid, e in rows.items()
                   if canon(e.get("key")) == want or e.get("venue_symbol") == symbol
                   or split_key(canon(e.get("key")))[0] == split_key(want)[0] == want))
    if park_id is not None:
        hits = [h for h in hits if h[1] == park_id]
    if not hits:
        raise KeyError(f"{symbol} has no parked order" + (f" {park_id}" if park_id else ""))
    pid = hits[0][1]
    entry = rows[pid]
    if filled_qty > 0 and not _is_stop(entry) and not (avg_price and float(avg_price) > 0):
        raise ValueError("avg_price is required when anything filled — the book needs the cost")

    _refuse_while_it_rests(entry, filled_qty)

    def book(e):
        if _stop_answered(e, filled_qty):
            return
        if filled_qty > 0:
            book_unconfirmed(e["key"], e, filled_qty, float(avg_price), source="user", pid=pid)

    if not settle(pid, book):
        raise KeyError(f"{symbol}: the parked order was settled meanwhile")
    if str(entry.get("venue") or "").split("__")[0] == "coinw" and entry.get("limit") and entry.get("client_order_id"):
        from lib import order_coinw
        order_coinw._forget(entry["client_order_id"])   # answered: not one a restart left behind
    from lib.portfolio import mark_park_released
    mark_park_released(pid, filled_qty > 0)
    logging.info(f"[unconfirmed] {entry['key']} park {pid} resolved by the user: filled {filled_qty:g}")
    return dict(entry, park_id=pid)
